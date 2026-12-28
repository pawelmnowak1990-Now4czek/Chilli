"""The database on the server was created from the MVP schema. We check that apply_schema adds
the new columns to it and does not touch existing rows (schema changes are additive only, CLAUDE.md).

tests/fixtures/schema_mvp.sql is a frozen copy of db/schema.sql from the moment the MVP was deployed (20.11.2026).
"""

from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from app import db
from app.config import settings

MVP_SCHEMA = Path(__file__).parent / "fixtures" / "schema_mvp.sql"


@pytest.fixture
def mvp_database(database_url: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """A separate database in the same temporary Postgres, created with the old schema."""
    with psycopg.connect(database_url, autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS chilli_mvp")
        conn.execute("CREATE DATABASE chilli_mvp")
    url = make_conninfo(database_url, dbname="chilli_mvp")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(MVP_SCHEMA.read_text())
        conn.execute("INSERT INTO saves (source_type, url, title) VALUES ('link', 'https://a.pl/x', 'stary')")
    monkeypatch.setattr(settings, "database_url", url)
    return url


def columns(conn: psycopg.Connection) -> set[str]:
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'saves'"
    ).fetchall()
    return {r[0] for r in rows}


def test_upgrade_dopisuje_kolumne_i_zostawia_wiersze(mvp_database: str) -> None:
    with psycopg.connect(mvp_database) as conn:
        assert "duplicate_of" not in columns(conn)

    db.apply_schema()
    db.apply_schema()  # a second time, like on the next restart: nothing may crash

    with psycopg.connect(mvp_database) as conn:
        assert "duplicate_of" in columns(conn)
        assert conn.execute("SELECT title FROM saves").fetchall() == [("stary",)]


def test_upgrade_dodaje_projekty_i_ocene(mvp_database: str) -> None:
    db.apply_schema()
    db.apply_schema()

    with psycopg.connect(mvp_database) as conn:
        assert "rated_at" in columns(conn)
        tables = {r[0] for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
        ).fetchall()}
        assert {"projects", "save_projects"} <= tables
        assert conn.execute("SELECT title, rated_at FROM saves").fetchall() == [("stary", None)]


def test_upgrade_adds_llm_calls_and_counts(mvp_database: str) -> None:
    """The model call counter (app/llm_usage.py) on an existing database: the table appears at start,
    counts, and a later restart (apply_schema again) keeps the counted rows."""
    from app import llm_usage

    with psycopg.connect(mvp_database) as conn:
        assert conn.execute("SELECT to_regclass('llm_calls')").fetchone() == (None,)

    db.apply_schema()
    llm_usage.record("rss", failed=False)
    llm_usage.record("rss", failed=True)
    db.apply_schema()

    with psycopg.connect(mvp_database) as conn:
        assert conn.execute("SELECT source, calls, failed FROM llm_calls").fetchall() == [("rss", 2, 1)]
        assert conn.execute("SELECT title FROM saves").fetchall() == [("stary",)]


def test_upgrade_adds_the_recall_tables(mvp_database: str) -> None:
    """tool_calls and status_log on an existing database; a later restart keeps their rows."""
    from app import search, tool_usage

    db.apply_schema()
    tool_usage.record("search_saves", "", failed=False)
    with psycopg.connect(mvp_database) as conn:
        save_id = conn.execute("SELECT id FROM saves").fetchone()[0]
        assert search.set_status(conn, save_id, "przejrzany")
    db.apply_schema()

    with psycopg.connect(mvp_database) as conn:
        assert conn.execute("SELECT tool, calls FROM tool_calls").fetchall() == [("search_saves", 1)]
        assert conn.execute("SELECT old_status, new_status FROM status_log").fetchall() == [("nowy", "przejrzany")]


def test_upgrade_fills_the_full_text_column_for_old_rows(mvp_database: str) -> None:
    db.apply_schema()
    db.apply_schema()

    with psycopg.connect(mvp_database) as conn:
        found = "SELECT title FROM saves WHERE search_text @@ plainto_tsquery('simple', %s)"
        assert conn.execute(found, ("stary",)).fetchall() == [("stary",)]
        conn.execute("UPDATE saves SET title = 'nowszy'")  # Postgres keeps the column up to date by itself
        assert conn.execute(found, ("nowszy",)).fetchall() == [("nowszy",)]
        assert conn.execute(found, ("stary",)).fetchall() == []
