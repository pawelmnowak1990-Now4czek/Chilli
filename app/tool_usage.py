"""How often AI assistants use the MCP tools, per day, tool and client program (table tool_calls).

Saving is easy to see, recall is not: until now nobody could say whether an assistant ever looks into
Chilli. Every tool call is counted, refused ones too. Only names and numbers are stored, never the
question, the arguments or the answer.

CountToolCalls is an MCP middleware: a function around every message the server receives. The library
(mcp 2.3.0, pinned) calls this interface provisional, so an update of `mcp` has to keep
tests/test_tool_usage.py green. Counting is an extra: a database error here is logged and swallowed.
"""

import logging
import re
from collections.abc import Awaitable, Callable, Sequence
from datetime import date, timedelta
from typing import Any

import anyio
import psycopg
from mcp.server.context import CallNext, HandlerResult, ServerRequestContext

from app.db import connect
from app.llm_usage import SUMMARY_DAYS, today

__all__ = ["SUMMARY_DAYS", "CountToolCalls", "client_name", "record", "summary", "today"]

log = logging.getLogger(__name__)

MAX_CLIENT_CHARS = 40


def client_name(user_agent: str | None) -> str:
    """'claude-code/2.1.0 (cli)' -> 'claude-code': the program without its version, so an update of the
    client does not start a new row. '' when the client sends no User-Agent."""
    program = (user_agent or "").split("/")[0]
    return re.sub(r"[^A-Za-z0-9 ._-]", "", program).strip()[:MAX_CLIENT_CHARS]


def record(tool: str, client: str, failed: bool) -> None:
    """Adds one call to today's row. Never raises."""
    try:
        with connect() as conn:
            conn.execute(
                """INSERT INTO tool_calls (day, tool, client, calls, failed)
                   VALUES (%s, %s, %s, 1, %s)
                   ON CONFLICT (day, tool, client) DO UPDATE
                   SET calls = tool_calls.calls + 1,
                       failed = tool_calls.failed + EXCLUDED.failed""",
                (today(), tool, client, 1 if failed else 0),
            )
    except Exception:
        log.exception("could not count a call of the tool %s", tool)


def summary(conn: psycopg.Connection, days: int = SUMMARY_DAYS) -> list[tuple[str, int, int]]:
    """(tool, calls, failed) for the last `days` days including today, most used first."""
    first_day: date = today() - timedelta(days=days - 1)
    rows = conn.execute(
        """SELECT tool, sum(calls)::int, sum(failed)::int
           FROM tool_calls
           WHERE day >= %s
           GROUP BY tool
           ORDER BY sum(calls) DESC, tool""",
        (first_day,),
    ).fetchall()
    return [(tool, calls, failed) for tool, calls, failed in rows]


class CountToolCalls:
    """Counts each tools/call after it ends and passes its result (or error) on unchanged.
    Connecting and listing the tools are not counted: every client does that, used or not."""

    def __init__(self, list_tools: Callable[[], Awaitable[Sequence[Any]]]) -> None:
        self._list_tools = list_tools
        self._names: set[str] | None = None

    async def __call__(self, ctx: ServerRequestContext[Any, Any], call_next: CallNext) -> HandlerResult:
        if ctx.method != "tools/call":
            return await call_next(ctx)
        failed = True  # stays True when call_next raises
        try:
            result = await call_next(ctx)
            # A refusal is an ordinary result marked as an error, as an object or as a dict.
            failed = bool(result.get("isError") if isinstance(result, dict) else getattr(result, "is_error", False))
            return result
        finally:
            tool = await self._known(ctx.params.get("name") if ctx.params else None)
            headers = getattr(ctx.request, "headers", None) or {}
            client = client_name(headers.get("user-agent"))
            # The database call is synchronous: a separate thread, so other requests do not wait.
            await anyio.to_thread.run_sync(record, tool, client, failed)

    async def _known(self, name: object) -> str:
        """The tool's name, or 'unknown': a client must not be able to fill the table with invented names."""
        if self._names is None:
            self._names = {tool.name for tool in await self._list_tools()}
        return name if isinstance(name, str) and name in self._names else "unknown"
