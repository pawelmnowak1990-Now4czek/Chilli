"""Topic notes: reading them (MCP list_topics / get_topic, export) and the small writes the curator needs.

A topic is a note the curator (app/curator.py) writes from many saves on one subject. Assistants only
read topics; there is deliberately no tool to edit one (they report gaps instead, app/gaps.py).
All SQL for the `topics` and `topic_saves` tables lives here.
"""

from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app.search import _jsonable

MAX_NAME_CHARS = 80


def list_topics(conn: psycopg.Connection, limit: int = 30) -> list[dict[str, Any]]:
    """Topics with the number of saves and open questions, the most recently curated first."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """SELECT t.name, count(s.id) AS saves, cardinality(t.open_questions) AS open_questions,
                      t.locked, t.curated_at
               FROM topics t
               LEFT JOIN topic_saves ts ON ts.topic_id = t.id
               LEFT JOIN saves s ON s.id = ts.save_id AND s.duplicate_of IS NULL  -- hidden ones do not count
               GROUP BY t.id
               ORDER BY t.curated_at DESC NULLS LAST, t.name
               LIMIT %s""",
            (limit,),
        )
        return [_jsonable(row) for row in cur.fetchall()]


def get_topic(conn: psycopg.Connection, name: str) -> dict[str, Any] | None:
    """The whole note: Markdown, open questions and its saves (newest first). The name in any letter case."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """SELECT id, name, note, open_questions, locked, created_at, curated_at
               FROM topics WHERE lower(name) = lower(%s)""",
            (clean_name(name),),
        )
        topic = cur.fetchone()
        if topic is None:
            return None
        cur.execute(
            """SELECT s.id, s.created_at, s.title, s.summary, s.url, s.status
               FROM topic_saves ts JOIN saves s ON s.id = ts.save_id
               WHERE ts.topic_id = %s AND s.duplicate_of IS NULL
               ORDER BY s.created_at DESC""",
            (topic["id"],),
        )
        saves = [_jsonable(row) for row in cur.fetchall()]
    result = _jsonable(topic)
    del result["id"]  # the name is the handle; the number means nothing outside the database
    result["saves"] = saves
    return result


def clean_name(name: str) -> str:
    """The one place topic names are normalised: single spaces, at most MAX_NAME_CHARS characters.
    Lookups and inserts both use it, so a long name finds the topic it created."""
    return " ".join(name.split())[:MAX_NAME_CHARS].strip()


def find_by_name(conn: psycopg.Connection, name: str) -> int | None:
    row = conn.execute("SELECT id FROM topics WHERE lower(name) = lower(%s)", (clean_name(name),)).fetchone()
    return row[0] if row else None


def create_topic(conn: psycopg.Connection, name: str) -> int:
    """A new topic without a note yet (curated_at NULL = waiting for its first note)."""
    clean = clean_name(name)
    if not clean:
        raise ValueError("topic name is empty")
    row = conn.execute("INSERT INTO topics (name) VALUES (%s) RETURNING id", (clean,)).fetchone()
    assert row is not None
    return row[0]


def add_saves(conn: psycopg.Connection, topic_id: int, save_ids: list[UUID]) -> int:
    """Adds saves to a topic. A save that already has a topic keeps it (one topic per save).
    Returns how many were added."""
    added = 0
    for save_id in save_ids:
        added += conn.execute(
            "INSERT INTO topic_saves (topic_id, save_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
            (topic_id, save_id),
        ).rowcount
    return added


def all_for_export(conn: psycopg.Connection) -> list[dict[str, Any]]:
    """Every topic with its note and save ids, for the ZIP export (app/export.py)."""
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """SELECT t.name, t.note, t.open_questions, t.locked, t.created_at, t.curated_at,
                      ARRAY(SELECT ts.save_id::text FROM topic_saves ts JOIN saves s ON s.id = ts.save_id
                            WHERE ts.topic_id = t.id ORDER BY s.created_at) AS saves
               FROM topics t ORDER BY lower(t.name)"""
        )
        return [_jsonable(row) for row in cur.fetchall()]
