"""Queries used by the MCP server: search, a single save, recent saves, status change.

Search is hybrid: it combines full-text results (exact words) and vector results (similar meaning)
with Reciprocal Rank Fusion: each result gets 1/(60 + position in the list) from every list
it appears on, and the points add up. So whatever ranks high on both lists wins.
"""

from datetime import date
from typing import Any
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from app.config import settings

STATUSES = ("nowy", "przejrzany", "wykorzystany", "archiwum")
# Stored values of the `kind` and `source_type` columns (CHECK in db/schema.sql). KINDS repeats
# app/vision.py Kind on purpose: importing vision here would pull the model providers into search.
KINDS = ("pomysł", "artykuł", "narzędzie", "produkt", "inne")
SOURCE_TYPES = ("screenshot", "link", "text")

# Columns returned in result lists (without the long content_text, so we do not flood the conversation).
# own_project: the project whose own site the save comes from (db/schema.sql, app/own_sites.py),
# NULL for an ordinary find. Every list shows it, so an assistant can tell the owner's own pages apart.
# topic: the name of the curator's topic note the save belongs to (app/topics.py), NULL when none,
# so an assistant can open the whole note with get_topic instead of reading saves one by one.
LIST_COLUMNS = (
    "s.id, s.created_at, s.source_type, s.title, s.summary, s.kind, s.tags, s.source_app, s.url, s.status, "
    "own_project(s.url) AS own_project, "
    "(SELECT t.name FROM topic_saves ts JOIN topics t ON t.id = ts.topic_id WHERE ts.save_id = s.id) AS topic"
)

# The column with the prepared full-text document of a save (db/schema.sql). Postgres keeps it up to date.
# Computing it in the query (to_tsvector over the whole text) took most of the search time: the planner
# underestimates that cost, reads every row and parses every text again.
FTS_DOCUMENT = "search_text"


def _jsonable(row: dict[str, Any]) -> dict[str, Any]:
    """We turn UUIDs and dates into text, because MCP sends results as JSON."""
    return {k: (str(v) if isinstance(v, UUID) or hasattr(v, "isoformat") else v) for k, v in row.items()}


def search_saves(
    conn: psycopg.Connection,
    query: str,
    query_vector: list[float],
    limit: int = 10,
    status: str | None = None,
    kind: str | None = None,
    source_type: str | None = None,
    tag: str | None = None,
    project: str | None = None,
    min_score: int = 1,
    days: int | None = None,
    since: str | None = None,
    until: str | None = None,
) -> list[dict[str, Any]]:
    """Best matches for `query`, optionally narrowed by filters (all of them must hold).

    project: only saves rated at least `min_score` for this project (name in any letter case).
    days: only saves from the last `days` days; since/until: ISO dates (YYYY-MM-DD), both inclusive,
    counted as calendar days in the owner's time zone. Bad filter values raise ValueError.
    """
    _check_status(status)
    params = _filter_params(conn, kind, source_type, tag, project, min_score, days, since, until)
    vector_text = "[" + ",".join(str(x) for x in query_vector) + "]"
    # eligible: the visible saves that pass every filter. Both lists are cut to it before their
    # LIMIT 50; filtering after the LIMIT (as status used to be) lost matches that ranked below
    # 50 unrelated saves. NULL parameters switch a filter off.
    # A screenshot hidden under a link (app/dedupe.py) still takes part in search, but its
    # hit counts for the link: coalesce(duplicate_of, id) = the link's id for a screenshot, its own id
    # for the rest. So the filters are checked on the link, and on each list we take the best hit
    # from the group (max ts_rank, min distance).
    # rank() rather than row_number(): equally good hits share a position. With row_number() a tie
    # was broken at random, and a save that matched best on both lists could lose to one that matched
    # on one list only (e.g. 2nd + 2nd scores 1/62 + 1/62, which is less than 1st + 3rd = 1/61 + 1/63).
    sql = f"""
        WITH eligible AS (
            SELECT s.id
            FROM saves s
            WHERE s.duplicate_of IS NULL
              AND (%(status)s::text IS NULL OR s.status = %(status)s)
              AND (%(kind)s::text IS NULL OR s.kind = %(kind)s)
              AND (%(source_type)s::text IS NULL OR s.source_type = %(source_type)s)
              -- @> (array contains) can use the GIN index on tags
              AND (%(tag)s::text IS NULL OR s.tags @> ARRAY[%(tag)s::text])
              AND (%(project)s::text IS NULL OR EXISTS (
                  SELECT 1 FROM save_projects sp JOIN projects p ON p.id = sp.project_id
                  WHERE sp.save_id = s.id AND lower(p.name) = lower(%(project)s) AND sp.score >= %(min_score)s))
              AND (%(days)s::int IS NULL OR s.created_at >= now() - make_interval(days => %(days)s))
              -- a date at midnight in the owner's time zone; `until` takes the whole day
              AND (%(since)s::date IS NULL OR s.created_at >= %(since)s::date::timestamp AT TIME ZONE %(tz)s)
              AND (%(until)s::date IS NULL OR s.created_at < (%(until)s::date + 1)::timestamp AT TIME ZONE %(tz)s)
        ),
        fts AS (
            SELECT coalesce(duplicate_of, id) AS id,
                   rank() OVER (ORDER BY max(ts_rank({FTS_DOCUMENT}, q)) DESC) AS rank
            FROM saves, plainto_tsquery('simple', %(query)s) AS q
            WHERE {FTS_DOCUMENT} @@ q
              AND coalesce(duplicate_of, id) IN (SELECT id FROM eligible)
            GROUP BY coalesce(duplicate_of, id)
            ORDER BY rank
            LIMIT 50
        ),
        vec AS (
            -- <=> is cosine distance from pgvector
            SELECT coalesce(duplicate_of, id) AS id,
                   rank() OVER (ORDER BY min(embedding <=> %(vector)s::vector)) AS rank
            FROM saves
            WHERE embedding IS NOT NULL
              AND coalesce(duplicate_of, id) IN (SELECT id FROM eligible)
            GROUP BY coalesce(duplicate_of, id)
            ORDER BY rank
            LIMIT 50
        )
        SELECT {LIST_COLUMNS},
               coalesce(1.0 / (60 + fts.rank), 0) + coalesce(1.0 / (60 + vec.rank), 0) AS score
        FROM saves s
        LEFT JOIN fts ON fts.id = s.id
        LEFT JOIN vec ON vec.id = s.id
        WHERE (fts.id IS NOT NULL OR vec.id IS NOT NULL)
        ORDER BY score DESC
        LIMIT %(limit)s
    """
    params.update({"query": query, "vector": vector_text, "status": status, "limit": limit})
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(sql, params)
        return [_jsonable(row) for row in cur.fetchall()]


def _check_status(status: str | None) -> None:
    """An unknown status is an error, not an empty result: the stored values are Polish, so an
    assistant that filters by "new" would otherwise tell the owner that nothing was saved."""
    if status is not None and status not in STATUSES:
        raise ValueError(f"unknown status {status!r}; allowed: {', '.join(STATUSES)}")


def _filter_params(
    conn: psycopg.Connection,
    kind: str | None,
    source_type: str | None,
    tag: str | None,
    project: str | None,
    min_score: int,
    days: int | None,
    since: str | None,
    until: str | None,
) -> dict[str, Any]:
    """Checks the search filters and returns them as SQL parameters.

    A wrong value is an error rather than an empty result: an assistant that mistyped a kind or a
    project would otherwise tell the owner that nothing was saved."""
    if kind is not None and kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}; allowed: {', '.join(KINDS)}")
    if source_type is not None and source_type not in SOURCE_TYPES:
        raise ValueError(f"unknown source_type {source_type!r}; allowed: {', '.join(SOURCE_TYPES)}")
    if project is not None and conn.execute(
        "SELECT 1 FROM projects WHERE lower(name) = lower(%s)", (project,)
    ).fetchone() is None:
        raise ValueError(f"no such project {project!r}; list_projects gives the list")
    if not 1 <= min_score <= 10:
        raise ValueError("min_score must be between 1 and 10")
    if min_score > 1 and project is None:
        raise ValueError("min_score needs project: scores are given per project")
    if days is not None and days < 1:
        raise ValueError("days must be at least 1")
    return {
        "kind": kind,
        "source_type": source_type,
        # Tags are stored lowercase without '#' (app/vision.py), so '#SQL' finds 'sql'.
        "tag": tag.strip().lstrip("#").lower() if tag else None,
        "project": project,
        "min_score": min_score,
        "days": days,
        "since": _iso_date("since", since),
        "until": _iso_date("until", until),
        "tz": settings.timezone,
    }


def _iso_date(name: str, value: str | None) -> date | None:
    """An ISO date (YYYY-MM-DD) from a filter, with an error message that names the filter."""
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{name} must be a date in the form YYYY-MM-DD, got {value!r}") from None


def get_save(conn: psycopg.Connection, save_id: UUID) -> dict[str, Any] | None:
    """Full save with text and note (without the vector).

    duplicate_of: the link this screenshot is hidden under; duplicates: screenshots hidden under this link.
    page_text: copy of the page at the address, only when it differs from content_text (e.g. a screenshot
    for which the page gave only a snippet); for a plain link it is the same content, so we do not repeat it.
    """
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""SELECT {LIST_COLUMNS}, s.content_text, s.note, s.processed_at, s.error, s.duplicate_of, s.remind_at,
                       CASE WHEN s.page_text IS DISTINCT FROM s.content_text THEN s.page_text END AS page_text,
                       ARRAY(SELECT d.id::text FROM saves d WHERE d.duplicate_of = s.id
                             ORDER BY d.created_at) AS duplicates
                FROM saves s WHERE s.id = %s""",
            (save_id,),
        )
        row = cur.fetchone()
    return _jsonable(row) if row else None


def list_recent(
    conn: psycopg.Connection, days: int = 7, status: str | None = None, limit: int = 20
) -> list[dict[str, Any]]:
    """Saves from the last `days` days, newest first."""
    _check_status(status)
    with conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"""SELECT {LIST_COLUMNS} FROM saves s
                WHERE s.created_at >= now() - make_interval(days => %(days)s)
                  AND s.duplicate_of IS NULL
                  AND (%(status)s::text IS NULL OR s.status = %(status)s)
                ORDER BY s.created_at DESC
                LIMIT %(limit)s""",
            {"days": days, "status": status, "limit": limit},
        )
        return [_jsonable(row) for row in cur.fetchall()]


def set_status(conn: psycopg.Connection, save_id: UUID, status: str, note: str | None = None) -> bool:
    """Changes the status (and optionally the note). Returns False when there is no such save.

    A status change clears the reminder (app/recall.py) when its date has already passed (the owner
    reacted to the reminder) or when the save is used or archived. A reminder for the future
    stays on a plain 'przejrzany': the AI often changes the status in passing.

    A real change also adds a row to status_log, so it is known when the decision was made."""
    _check_status(status)
    with conn.transaction():  # the change and its log row: both or neither
        # FOR UPDATE: a second change of the same save waits here, so each one logs the right old status.
        row = conn.execute("SELECT status FROM saves WHERE id = %s FOR UPDATE", (save_id,)).fetchone()
        if row is None:
            return False
        conn.execute(
            """UPDATE saves SET status = %(status)s, note = coalesce(%(note)s, note),
                   remind_at = CASE
                       WHEN %(status)s IN ('wykorzystany', 'archiwum')
                         OR remind_at <= (now() AT TIME ZONE %(tz)s)::date THEN NULL
                       ELSE remind_at END
               WHERE id = %(id)s""",
            {"status": status, "note": note, "id": save_id, "tz": settings.timezone},
        )
        if row[0] != status:
            conn.execute(
                "INSERT INTO status_log (save_id, old_status, new_status) VALUES (%s, %s, %s)",
                (save_id, row[0], status),
            )
    return True
