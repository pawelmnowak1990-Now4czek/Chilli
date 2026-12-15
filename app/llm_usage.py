"""How many model calls Chilli made, per day and per source (table llm_calls).

The model runs on the owner's key, and much of the work happens in the background where nobody
sees it: rating RSS entries, the nightly curator, project ratings. This module counts every call so
the owner can see what costs what (`python -m app.doctor`, or the SQL in docs/dev/47-llm-call-counter.md).

CountingProvider wraps a real provider (app/llm/factory.py get_provider) and records each call after
it ends, successful or not. Counting is an extra: a database error here is logged and swallowed, it
never breaks or changes the model call itself.
"""

import logging
from datetime import date, datetime, timedelta
from typing import Literal

import psycopg

from app import db
from app.config import settings
from app.llm.base import LLMProvider, Part, T

log = logging.getLogger(__name__)

# Where a call comes from. Stored as plain text, so a new source needs no schema change.
#   save    - describing a save (screenshot, link, text), including photos attached to an X post
#   rating  - rating a save against the owner's projects (app/relevance.py)
#   rss     - rating RSS entries against the owner's projects (app/feeds.py)
#   curator - grouping saves and writing topic notes (app/curator.py)
#   doctor  - the connection test in python -m app.doctor
Source = Literal["save", "rating", "rss", "curator", "doctor"]

SUMMARY_DAYS = 7


def today() -> date:
    """Today in the owner's time zone (TIMEZONE), not the server's: "yesterday" means the owner's yesterday."""
    return datetime.now(settings.zone()).date()


def record(source: str, failed: bool) -> None:
    """Adds one call to today's row for `source`. Never raises.

    One short connection per call: a model call takes seconds and costs money, so one INSERT next to
    it is negligible, and nothing is lost if the service stops (an in-memory counter would lose it).
    """
    try:
        with db.connect() as conn:
            conn.execute(
                """INSERT INTO llm_calls (day, source, calls, failed)
                   VALUES (%s, %s, 1, %s)
                   ON CONFLICT (day, source) DO UPDATE
                   SET calls = llm_calls.calls + 1,
                       failed = llm_calls.failed + EXCLUDED.failed""",
                (today(), source, 1 if failed else 0),
            )
    except Exception:  # noqa: BLE001 - counting must never break the model call it counts
        log.exception("could not count a model call (source %s)", source)


def summary(conn: psycopg.Connection, days: int = SUMMARY_DAYS) -> list[tuple[str, int, int]]:
    """(source, calls, failed) for the last `days` days including today, most calls first.
    `calls` includes the failed ones."""
    first_day = today() - timedelta(days=days - 1)
    rows = conn.execute(
        """SELECT source, sum(calls)::int, sum(failed)::int
           FROM llm_calls
           WHERE day >= %s
           GROUP BY source
           ORDER BY sum(calls) DESC, source""",
        (first_day,),
    ).fetchall()
    return [(source, calls, failed) for source, calls, failed in rows]


class CountingProvider:
    """A provider that counts each parse() call under `source`, then returns or re-raises exactly
    what the wrapped provider did. One parse() is one count, even if the provider retried inside it."""

    def __init__(self, inner: LLMProvider, source: str) -> None:
        self.inner = inner
        self.source = source

    def parse(self, *, system: str, content: list[Part], schema: type[T], max_tokens: int, model: str) -> T:
        try:
            answer = self.inner.parse(system=system, content=content, schema=schema, max_tokens=max_tokens, model=model)
        except Exception:
            record(self.source, failed=True)
            raise
        record(self.source, failed=False)
        return answer
