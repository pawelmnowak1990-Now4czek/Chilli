"""Measuring recall: the tool call counter (app/tool_usage.py) and the status log (app/search.py set_status).

Calls go over HTTP to the real MCP server, so the tests also prove that the counter is plugged in."""

from contextlib import contextmanager
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import db, doctor, search, tool_usage
from app.config import settings
from app.doctor import OK, WARN
from tests.test_mcp import initialize, mcp, mcp_client, rpc  # noqa: F401 - pytest fixtures


def call(client: TestClient, tool: str, **arguments: Any) -> dict[str, Any]:
    return rpc(client, "tools/call", {"name": tool, "arguments": arguments}).json()


def counted(conn: psycopg.Connection) -> list[tuple[Any, ...]]:
    return conn.execute("SELECT tool, calls, failed FROM tool_calls ORDER BY tool").fetchall()


def new_save(conn: psycopg.Connection, status: str = "nowy") -> UUID:
    return conn.execute(
        "INSERT INTO saves (source_type, status) VALUES ('link', %s) RETURNING id", (status,)
    ).fetchone()[0]


def log(conn: psycopg.Connection) -> list[tuple[Any, ...]]:
    return conn.execute("SELECT save_id, old_status, new_status FROM status_log ORDER BY id").fetchall()


# --- tool calls -------------------------------------------------------------------------------


def test_each_tool_call_is_counted(mcp: TestClient, db_conn: psycopg.Connection) -> None:  # noqa: F811
    call(mcp, "list_recent")
    call(mcp, "list_recent", days=3)
    call(mcp, "list_projects")
    assert counted(db_conn) == [("list_projects", 1, 0), ("list_recent", 2, 0)]
    assert db_conn.execute("SELECT DISTINCT day FROM tool_calls").fetchall() == [(tool_usage.today(),)]


def test_connecting_and_listing_tools_is_not_use(mcp: TestClient, db_conn: psycopg.Connection) -> None:  # noqa: F811
    initialize(mcp)
    rpc(mcp, "tools/list")
    assert counted(db_conn) == []


def test_a_refused_call_counts_as_failed_and_keeps_its_message(mcp: TestClient, db_conn: psycopg.Connection) -> None:  # noqa: F811
    result = call(mcp, "list_recent", status="new")["result"]
    assert result["isError"] is True and "unknown status 'new'" in result["content"][0]["text"]
    assert counted(db_conn) == [("list_recent", 1, 1)]


def test_an_invented_tool_name_makes_no_row_of_its_own(mcp: TestClient, db_conn: psycopg.Connection) -> None:  # noqa: F811
    call(mcp, "drop_everything")
    call(mcp, "something_else")
    assert counted(db_conn) == [("unknown", 2, 2)]


def test_a_broken_counter_does_not_break_the_tool(
    mcp: TestClient, db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    @contextmanager
    def broken():
        raise psycopg.OperationalError("down")
        yield

    # Only the counter's connection breaks; the tools keep theirs.
    monkeypatch.setattr(tool_usage, "connect", broken)
    assert call(mcp, "list_projects")["result"].get("isError") is not True


@pytest.mark.parametrize(
    ("user_agent", "client"),
    [
        ("claude-code/2.1.0 (cli)", "claude-code"),
        ("Claude-User", "Claude-User"),
        ("", ""),
        (None, ""),
        ("x" * 500 + "/1", "x" * 40),
        ("evil\x00<b>name/1", "evilbname"),
    ],
)
def test_client_name(user_agent: str | None, client: str) -> None:
    assert tool_usage.client_name(user_agent) == client


def test_clients_are_counted_apart(mcp: TestClient, db_conn: psycopg.Connection) -> None:  # noqa: F811
    for agent in ("one/1.0", "two/9"):
        mcp.headers["User-Agent"] = agent
        call(mcp, "list_projects")
    assert db_conn.execute("SELECT client, calls FROM tool_calls ORDER BY client").fetchall() == [("one", 1), ("two", 1)]


def test_the_day_is_the_owners_day(monkeypatch: pytest.MonkeyPatch) -> None:
    for zone in ("Pacific/Kiritimati", "Pacific/Pago_Pago"):  # UTC+14 and UTC-11: never the same date
        monkeypatch.setattr(settings, "timezone", zone)
        assert tool_usage.today() == datetime.now(ZoneInfo(zone)).date()


def test_doctor_line(db_conn: psycopg.Connection) -> None:
    name = "assistant tool calls (7 days)"
    assert doctor.check_tool_usage(db.connect) == doctor.Result(OK, name, "none counted yet")
    tool_usage.record("search_saves", "a", failed=False)
    tool_usage.record("search_saves", "b", failed=True)
    tool_usage.record("get_topic", "a", failed=False)
    db_conn.execute("INSERT INTO tool_calls (day, tool, calls) VALUES (%s - 7, 'get_save', 50)", (tool_usage.today(),))
    assert doctor.check_tool_usage(db.connect) == doctor.Result(
        OK, name, "3 in total: search_saves 2 (1 failed), get_topic 1"
    )

    @contextmanager
    def broken():
        raise psycopg.OperationalError("down")
        yield

    assert doctor.check_tool_usage(broken).status == WARN


# --- status log -------------------------------------------------------------------------------


def test_every_real_status_change_is_logged(db_conn: psycopg.Connection) -> None:
    save_id = new_save(db_conn)
    search.set_status(db_conn, save_id, "przejrzany")
    search.set_status(db_conn, save_id, "wykorzystany", note="x")
    assert log(db_conn) == [(save_id, "nowy", "przejrzany"), (save_id, "przejrzany", "wykorzystany")]


def test_no_change_no_row(db_conn: psycopg.Connection) -> None:
    save_id = new_save(db_conn)
    assert search.set_status(db_conn, save_id, "nowy", note="only a note") is True
    assert search.set_status(db_conn, uuid4(), "archiwum") is False
    with pytest.raises(ValueError):
        search.set_status(db_conn, save_id, "done")
    assert log(db_conn) == []
    assert db_conn.execute("SELECT note FROM saves").fetchone() == ("only a note",)


def test_the_log_goes_with_its_save(db_conn: psycopg.Connection) -> None:
    save_id = new_save(db_conn)
    search.set_status(db_conn, save_id, "archiwum")
    db_conn.execute("DELETE FROM saves")
    assert log(db_conn) == []
