"""The review queue: everything that waits for one decision from the owner, in one call.

The owner saves a lot but rarely decides: most saves stay `nowy`, candidate gaps are never
confirmed, failed saves are never retried. The digests are read-only by rule, so nothing in them
asks for a decision. review_queue gathers the open decisions for the "Weekly decisions" prompt
(docs/guides/digests.md), which asks yes/no questions and acts only on the owner's answers.

Four sections, each a list cut to `limit`, plus `counts` with the full totals (the lists are short
on purpose, the totals show how much is left):
- candidate_gaps: knowledge gaps a newer save may answer (gaps.list_gaps, status 'candidate');
- due_reminders: saves whose reminder date has come (recall.due_reminders);
- stale_saves: useful saves nobody looked at for two weeks (new SQL below);
- failed_saves: saves whose processing failed (saves.list_failed).
"""

from datetime import date
from typing import Any

import psycopg
from psycopg.rows import dict_row

from app import gaps, recall, saves
from app.config import settings
from app.search import LIST_COLUMNS, _jsonable

# A save is stale after this many days in status `nowy`, and only worth asking about with at least
# this score in an active project. The same numbers as "From the archive" (app/recall.py), so the
# two features agree on what "forgotten but useful" means. Constants: a product decision.
STALE_MIN_DAYS = recall.ARCHIVE_MIN_DAYS
STALE_MIN_SCORE = recall.ARCHIVE_MIN_SCORE

# Each save's best score in an active project. A save rated only for finished projects has no row.
_BEST_SCORE = """
    SELECT sp.save_id, max(sp.score) AS best_score
    FROM save_projects sp JOIN projects p ON p.id = sp.project_id
    WHERE p.active
    GROUP BY sp.save_id
"""

# The stale-save conditions, shared by the list and its count so the two cannot drift apart.
# Days are counted on the local date (TIMEZONE), like from_archive: saved 14 days ago counts.
_STALE_WHERE = """
    s.status = 'nowy'
    AND s.duplicate_of IS NULL                -- a hidden duplicate is decided through the save it duplicates
    AND own_project(s.url) IS NULL            -- the owner's own pages are not finds to decide on
    AND s.remind_at IS NULL                   -- a reminder is a decision already ("later"); due ones have their own section
    AND scored.best_score >= %(min_score)s
    AND (s.created_at AT TIME ZONE %(tz)s)::date <= %(today)s::date - %(min_days)s
"""


def _stale_params(today: date) -> dict[str, Any]:
    return {"min_score": STALE_MIN_SCORE, "tz": settings.timezone, "today": today, "min_days": STALE_MIN_DAYS}


def stale_saves(conn: psycopg.Connection, limit: int = 10, today: date | None = None) -> list[dict[str, Any]]:
    """Saves still `nowy` after STALE_MIN_DAYS with a STALE_MIN_SCORE+ score in an active project,
    best score first, then oldest first. `usefulness` is the best score, `projects` the active
    projects' scores and reasons (as in from_archive), `age_days` the days since saving."""
    if today is None:
        today = recall.local_today(conn)
    sql = f"""
        WITH scored AS ({_BEST_SCORE})
        SELECT {LIST_COLUMNS}, scored.best_score AS usefulness,
               %(today)s::date - (s.created_at AT TIME ZONE %(tz)s)::date AS age_days,
               (SELECT json_agg(json_build_object('project', p.name, 'score', sp.score, 'reason', sp.reason)
                                ORDER BY sp.score DESC, p.name)
                FROM save_projects sp JOIN projects p ON p.id = sp.project_id
                WHERE sp.save_id = s.id AND p.active) AS projects
        FROM scored JOIN saves s ON s.id = scored.save_id
        WHERE {_STALE_WHERE}
        ORDER BY scored.best_score DESC, s.created_at
        LIMIT %(limit)s
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, {**_stale_params(today), "limit": limit})
        return [_jsonable(row) for row in cur.fetchall()]


def _count(conn: psycopg.Connection, sql: str, params: dict[str, Any]) -> int:
    row = conn.execute(sql, params).fetchone()
    assert row is not None  # count(*) always returns one row
    return row[0]


def counts(conn: psycopg.Connection, today: date) -> dict[str, int]:
    """Full totals for each section, without the limit.

    The WHERE clauses repeat those of gaps.list_gaps, recall.due_reminders and saves.list_failed;
    tests/test_review.py checks that each total matches its list. `nowy_older_than_14_days` is
    every visible save still `nowy` after STALE_MIN_DAYS, scored or not: the size of the backlog,
    of which stale_saves are the ones worth asking about."""
    return {
        "candidate_gaps": _count(conn, "SELECT count(*) FROM knowledge_gaps WHERE status = 'candidate'", {}),
        "due_reminders": _count(
            conn,
            "SELECT count(*) FROM saves s WHERE s.remind_at <= %(today)s AND s.duplicate_of IS NULL",
            {"today": today},
        ),
        "stale_saves": _count(
            conn,
            f"WITH scored AS ({_BEST_SCORE}) SELECT count(*) FROM scored JOIN saves s ON s.id = scored.save_id"
            f" WHERE {_STALE_WHERE}",
            _stale_params(today),
        ),
        "failed_saves": _count(
            conn, "SELECT count(*) FROM saves WHERE error IS NOT NULL AND duplicate_of IS NULL", {}
        ),
        "nowy_older_than_14_days": _count(
            conn,
            """SELECT count(*) FROM saves s
               WHERE s.status = 'nowy' AND s.duplicate_of IS NULL
                 AND (s.created_at AT TIME ZONE %(tz)s)::date <= %(today)s::date - %(min_days)s""",
            {"tz": settings.timezone, "today": today, "min_days": STALE_MIN_DAYS},
        ),
    }


def review_queue(conn: psycopg.Connection, limit: int = 10, today: date | None = None) -> dict[str, Any]:
    """All four sections, each cut to `limit`, and their full totals in `counts`."""
    if today is None:
        today = recall.local_today(conn)
    return {
        "candidate_gaps": gaps.list_gaps(conn, status="candidate", limit=limit),
        "due_reminders": recall.due_reminders(conn, limit=limit, today=today),
        "stale_saves": stale_saves(conn, limit=limit, today=today),
        "failed_saves": saves.list_failed(conn, limit=limit),
        "counts": counts(conn, today),
    }
