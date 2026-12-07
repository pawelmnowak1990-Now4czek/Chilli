"""Search misses: questions asked through search_saves that found nothing close.

A miss is a gap signal that needs no help from the assistant: if the owner keeps asking about
something Chilli does not have, that is worth knowing. It stores the text of the owner's questions,
so it is off unless LOG_SEARCH_MISSES=true.

What counts as a miss: no full-text hit at all, and no save within `max_distance` (GAP_MATCH_DISTANCE)
of the query. The result count alone says nothing, because the vector half of the search always
returns the nearest saves, however far they are.

The curator (app/curator.py) turns repeated misses into knowledge gaps; a one-off miss stays here.
"""

from dataclasses import dataclass

import psycopg

from app.search import FTS_DOCUMENT


@dataclass
class MissCheck:
    is_miss: bool
    best_distance: float | None  # None when no save has a vector yet


def check(conn: psycopg.Connection, query: str, query_vector: list[float], max_distance: float) -> MissCheck:
    """Whether a search for `query` found nothing close. Hidden duplicates count too: they are searched."""
    vector_text = "[" + ",".join(str(x) for x in query_vector) + "]"
    row = conn.execute(
        f"""SELECT EXISTS (SELECT 1 FROM saves, plainto_tsquery('simple', %(query)s) AS q
                           WHERE {FTS_DOCUMENT} @@ q),
                   (SELECT min(embedding <=> %(vector)s::vector) FROM saves WHERE embedding IS NOT NULL)""",
        {"query": query, "vector": vector_text},
    ).fetchone()
    assert row is not None
    has_text_hit, best = row
    best_distance = float(best) if best is not None else None
    close_enough = best_distance is not None and best_distance <= max_distance
    return MissCheck(is_miss=not has_text_hit and not close_enough, best_distance=best_distance)


def log_if_miss(conn: psycopg.Connection, query: str, query_vector: list[float], max_distance: float) -> bool:
    """Stores the query when it is a miss. Returns whether it was stored. A blank query is never stored:
    it says nothing and could not become a gap (report_gap refuses an empty question)."""
    if not query.strip():
        return False
    result = check(conn, query, query_vector, max_distance)
    if not result.is_miss:
        return False
    conn.execute(
        "INSERT INTO search_misses (query, best_distance, embedding) VALUES (%s, %s, %s::vector)",
        (query.strip(), result.best_distance, "[" + ",".join(str(x) for x in query_vector) + "]"),
    )
    return True
