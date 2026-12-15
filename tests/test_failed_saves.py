"""Failed saves over MCP: list_failed_saves and retry_save (docs/dev/43-failed-saves-tools.md).

The tools are called directly as async functions (anyio.run); tests/test_mcp.py checks they are
listed by the server. The background thread is replaced by one that runs at once, and the model,
network and embedding model are replaced, so a retry finishes inside the test.
"""

import functools
from typing import Any
from uuid import UUID, uuid4

import anyio
import psycopg
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from app import fetch, mcp_server, processing, saves
from app.link_analysis import LinkAnalysis


def insert_link(
    conn: psycopg.Connection, url: str, error: str | None = None, age_minutes: int = 0, duplicate_of: UUID | None = None
) -> UUID:
    """A link save created `age_minutes` ago, with the given error (None = processed fine)."""
    save_id = uuid4()
    saves.insert_capture(conn, save_id, source_type="link", url=url)
    conn.execute(
        """UPDATE saves SET error = %s, duplicate_of = %s, title = 'stary',
               created_at = now() - make_interval(mins => %s),
               processed_at = CASE WHEN %s::text IS NULL THEN now() END
           WHERE id = %s""",
        (error, duplicate_of, age_minutes, error, save_id),
    )
    return save_id


def error_of(conn: psycopg.Connection, save_id: UUID) -> str | None:
    return conn.execute("SELECT error FROM saves WHERE id = %s", (save_id,)).fetchone()[0]


class RunAtOnce:
    """Stands in for threading.Thread: start() runs the target in the test's own thread."""

    started: list[tuple[Any, tuple[Any, ...]]] = []

    def __init__(self, target: Any, args: tuple[Any, ...] = (), daemon: bool = False) -> None:
        self.target, self.args = target, args
        assert daemon, "a retry must not keep the service from stopping"

    def start(self) -> None:
        RunAtOnce.started.append((self.target, self.args))
        self.target(*self.args)


@pytest.fixture
def fake_processing(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Runs retries at once with a fake model and embedding; `pages` decides what each fetch returns."""
    pages: dict[str, Any] = {}

    def fetch_page(url: str) -> fetch.FetchedPage:
        result = pages[url]
        if isinstance(result, Exception):
            raise result
        return result

    def analyze_page(url: str, text: str, title: str | None, author: str | None) -> LinkAnalysis:
        return LinkAnalysis(title="Nowy tytuł", summary="Opis.", kind="artykuł", tags=["test"], source_app=None)

    real = processing.process_save
    monkeypatch.setattr(processing, "process_save", functools.partial(
        real, analyze_page=analyze_page, fetch_page=fetch_page, embed=lambda text: [0.1] * 384,
        rate=lambda *args: [],
    ))
    monkeypatch.setattr(mcp_server.threading, "Thread", RunAtOnce)
    RunAtOnce.started = []
    return pages


def test_list_failed_newest_first_without_duplicates_and_ok_saves(db_conn: psycopg.Connection) -> None:
    older = insert_link(db_conn, "https://a.example/1", error="FetchError: HTTP 500", age_minutes=30)
    newer = insert_link(db_conn, "https://a.example/2", error="FetchError: timeout", age_minutes=5)
    insert_link(db_conn, "https://a.example/3")  # processed fine
    insert_link(db_conn, "https://a.example/4", error="FetchError: HTTP 404", duplicate_of=older)

    listed = anyio.run(mcp_server.list_failed_saves)

    assert [row["id"] for row in listed] == [str(newer), str(older)]
    assert set(listed[0]) == {"id", "created_at", "source_type", "url", "title", "error"}
    assert listed[0]["error"] == "FetchError: timeout" and listed[0]["url"] == "https://a.example/2"
    assert isinstance(listed[0]["created_at"], str)  # JSON-ready for MCP


def test_list_failed_respects_limit(db_conn: psycopg.Connection) -> None:
    for minute in range(3):
        insert_link(db_conn, f"https://a.example/{minute}", error="boom", age_minutes=minute)
    assert len(saves.list_failed(db_conn, limit=2)) == 2


def test_retry_success_clears_the_error(db_conn: psycopg.Connection, fake_processing: dict[str, Any]) -> None:
    save_id = insert_link(db_conn, "https://a.example/ok", error="FetchError: HTTP 500")
    fake_processing["https://a.example/ok"] = fetch.FetchedPage(text="Pełna treść strony.", title="Strona")

    answer = anyio.run(mcp_server.retry_save, str(save_id))

    assert answer == {"id": str(save_id), "status": "retrying"}
    assert RunAtOnce.started[0][1] == (save_id,)
    title, processed_at, error = db_conn.execute(
        "SELECT title, processed_at, error FROM saves WHERE id = %s", (save_id,)
    ).fetchone()
    assert (title, error) == ("Nowy tytuł", None) and processed_at is not None
    assert saves.list_failed(db_conn) == []


def test_retry_that_fails_again_keeps_an_error(db_conn: psycopg.Connection, fake_processing: dict[str, Any]) -> None:
    save_id = insert_link(db_conn, "https://a.example/down", error="FetchError: HTTP 500")
    fake_processing["https://a.example/down"] = fetch.FetchError("HTTP 503")

    assert anyio.run(mcp_server.retry_save, str(save_id))["status"] == "retrying"

    assert error_of(db_conn, save_id) == "FetchError: HTTP 503"
    assert [row["id"] for row in saves.list_failed(db_conn)] == [str(save_id)]


@pytest.mark.parametrize("case", ["ok", "duplicate", "unknown"])
def test_retry_refuses_saves_that_did_not_fail(
    db_conn: psycopg.Connection, fake_processing: dict[str, Any], case: str
) -> None:
    kept = insert_link(db_conn, "https://a.example/kept")
    save_id = {
        "ok": kept,
        "duplicate": insert_link(db_conn, "https://a.example/dup", error="boom", duplicate_of=kept),
        "unknown": uuid4(),
    }[case]
    expected = {"ok": "no processing error", "duplicate": f"hidden duplicate of {kept}", "unknown": "no save"}[case]

    with pytest.raises(ToolError, match=expected):
        anyio.run(mcp_server.retry_save, str(save_id))

    assert RunAtOnce.started == []
    if case == "duplicate":
        assert error_of(db_conn, save_id) == "boom"  # refused: left as it was


def test_second_retry_of_the_same_save_is_refused(db_conn: psycopg.Connection) -> None:
    """The first claim clears the error, so a second call while the retry runs finds nothing to retry."""
    save_id = insert_link(db_conn, "https://a.example/twice", error="boom")
    assert saves.claim_retry(db_conn, save_id) is True
    assert saves.claim_retry(db_conn, save_id) is False
    assert "nothing to retry" in saves.retry_refusal(db_conn, save_id)
