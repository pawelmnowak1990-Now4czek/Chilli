"""Search misses (stage 7c): a search with no full-text hit and nothing close in meaning is logged."""

import psycopg

from app import search_misses


def unit(index: int) -> list[float]:
    """A unit vector along one axis: distance 0 to itself, 1 to any other axis."""
    vector = [0.0] * 384
    vector[index] = 1.0
    return vector


def vector_text(vector: list[float]) -> str:
    return "[" + ",".join(str(x) for x in vector) + "]"


def insert_save(conn: psycopg.Connection, title: str, vector: list[float]) -> None:
    conn.execute(
        "INSERT INTO saves (source_type, title, summary, content_text, embedding) VALUES ('link', %s, '', '', %s::vector)",
        (title, vector_text(vector)),
    )


def test_unrelated_query_is_a_miss_with_its_best_distance(db_conn: psycopg.Connection) -> None:
    insert_save(db_conn, "Tomatoes in pots", unit(0))
    result = search_misses.check(db_conn, "kubernetes ingress", unit(1), max_distance=0.15)
    assert result.is_miss is True
    assert abs(result.best_distance - 1.0) < 1e-6


def test_close_meaning_is_not_a_miss(db_conn: psycopg.Connection) -> None:
    insert_save(db_conn, "Tomatoes in pots", unit(0))
    assert search_misses.check(db_conn, "growing vegetables", unit(0), max_distance=0.15).is_miss is False


def test_a_full_text_hit_is_not_a_miss_even_when_far_in_meaning(db_conn: psycopg.Connection) -> None:
    insert_save(db_conn, "Tomatoes in pots", unit(0))
    assert search_misses.check(db_conn, "tomatoes", unit(1), max_distance=0.15).is_miss is False


def test_empty_base_is_a_miss_without_distance(db_conn: psycopg.Connection) -> None:
    result = search_misses.check(db_conn, "anything", unit(1), max_distance=0.15)
    assert result.is_miss is True and result.best_distance is None


def test_log_if_miss_stores_only_misses(db_conn: psycopg.Connection) -> None:
    insert_save(db_conn, "Tomatoes in pots", unit(0))
    assert search_misses.log_if_miss(db_conn, "  kubernetes ingress ", unit(1), 0.15) is True
    assert search_misses.log_if_miss(db_conn, "tomatoes", unit(0), 0.15) is False
    rows = db_conn.execute("SELECT query, handled_at FROM search_misses").fetchall()
    assert rows == [("kubernetes ingress", None)]


def test_blank_query_is_never_stored(db_conn: psycopg.Connection) -> None:
    assert search_misses.log_if_miss(db_conn, "   ", unit(1), 0.15) is False
    assert db_conn.execute("SELECT count(*) FROM search_misses").fetchone()[0] == 0
