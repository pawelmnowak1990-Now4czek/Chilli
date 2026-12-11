"""The nightly curator run (CURATOR_ENABLED=true): once a night at CURATOR_TIME in TIMEZONE.

A thread in the service wakes every few minutes and asks one question: has the last scheduled moment
(the "slot", e.g. today 03:30 local, or yesterday 03:30 before that) been handled yet? If not, it
handles it once:
- a run started at or after the slot (also one started by hand) already covers it;
- with nothing new to do (curator.has_work), the night is skipped: no model call, no curator_runs row;
- otherwise one curator run, within CURATOR_MAX_TOPICS model calls.
Either way the slot is stored in curator_schedule, so the night is never handled twice.

Why a fixed local time and not "every 24 hours": an interval counts from the start of the service, so
every deploy or restart would move the run and could pay for an extra one. With slots, a restart costs
nothing, and a server that was down at 03:30 catches up once when it comes back, not once per night
missed. The first slot after the setting is turned on is the most recent one, so the first run comes a
few minutes after the restart that turned it on (when there is something to do).

Time zones: the slot is built in TIMEZONE and compared as a moment in UTC. On the night clocks go
forward a time that does not exist (02:30 in much of Europe) runs an hour later on the clock; on the
night they go back a time that happens twice runs on its first occurrence. Either way: once.
"""

import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import psycopg

from app import curator, db
from app.config import settings

log = logging.getLogger(__name__)

# How often the thread checks whether a slot is due. The run starts at most this late after CURATOR_TIME.
CHECK_EVERY_SECONDS = 300
# The first check waits this long after startup, so it does not add to loading the model and backlog.
FIRST_CHECK_SECONDS = 120


def last_slot(now: datetime, at: time, zone: ZoneInfo) -> datetime:
    """The most recent scheduled moment at or before `now`, in UTC.

    `datetime.combine(..., tzinfo=zone)` gives the wall-clock time in that zone. Python compares two
    datetimes with the same tzinfo by their wall-clock time only, so both sides go to UTC first."""
    now_utc = now.astimezone(UTC)
    local_day = now_utc.astimezone(zone).date()
    slot = datetime.combine(local_day, at, tzinfo=zone).astimezone(UTC)
    if slot > now_utc:
        slot = datetime.combine(local_day - timedelta(days=1), at, tzinfo=zone).astimezone(UTC)
    return slot


def slot_handled(conn: psycopg.Connection, slot: datetime) -> bool:
    """Handled = stored in curator_schedule, or a run (nightly or by hand) started at or after it.
    A run killed half way still counts: it is retried on the next night, not in a loop of restarts."""
    row = conn.execute(
        """SELECT EXISTS (SELECT 1 FROM curator_schedule WHERE checked_slot >= %(slot)s)
               OR EXISTS (SELECT 1 FROM curator_runs WHERE started_at >= %(slot)s)""",
        {"slot": slot},
    ).fetchone()
    assert row is not None
    return bool(row[0])


def mark_handled(conn: psycopg.Connection, slot: datetime) -> None:
    conn.execute(
        """INSERT INTO curator_schedule (id, checked_slot) VALUES (1, %s)
           ON CONFLICT (id) DO UPDATE SET checked_slot = greatest(curator_schedule.checked_slot, EXCLUDED.checked_slot)""",
        (slot,),
    )


def check_once(now: datetime, start_run: Callable[[], curator.RunReport]) -> str:
    """One check. Returns what happened, for the log and the tests:
    'not due', 'nothing to do', 'busy' (a run by hand holds the lock), 'ran' or 'failed'."""
    slot = last_slot(now, settings.curator_clock(), settings.zone())
    with db.connect() as conn:
        if slot_handled(conn, slot):
            return "not due"
        work = curator.has_work(conn, settings.curator_min_saves)
        if not work:
            mark_handled(conn, slot)
            log.info("curator: nothing new for the run of %s", slot.astimezone(settings.zone()).isoformat())
            return "nothing to do"
    # The slot is marked before the run starts: if the run fails or the process dies half way, the
    # night is not retried in a loop. The curator_runs row (with its error) shows what happened.
    with db.connect() as conn:
        mark_handled(conn, slot)
    try:
        report = start_run()
    except curator.CuratorBusy:
        log.info("curator: a run started by hand is in progress; it covers this night")
        return "busy"
    except Exception:
        log.exception("curator: nightly run failed")
        return "failed"
    log.info(
        "curator: nightly run done: %s saves assigned, %s notes written, %s model calls, %s errors",
        report.saves_assigned, report.topics_written, report.llm_calls, len(report.errors),
    )
    return "ran"


def _start_run() -> curator.RunReport:
    from app import embeddings

    provider, model = curator._provider_and_model()
    return curator.run(provider, model, embeddings.embed_query, settings.curator_max_topics, settings.curator_min_saves)


def _loop(stop: threading.Event, clock: Callable[[], datetime]) -> None:
    # stop.wait(n) sleeps n seconds, or less if stop is set; it returns True once stop is set.
    if stop.wait(FIRST_CHECK_SECONDS):
        return
    while True:
        try:
            check_once(clock(), _start_run)
        except Exception:
            log.exception("curator: schedule check failed")
        if stop.wait(CHECK_EVERY_SECONDS):
            return


def start_background_schedule() -> threading.Thread | None:
    """Starts the nightly-run thread when CURATOR_ENABLED is true. Same process as the service, so the
    embedding model is loaded once (see app/feeds.py)."""
    if not settings.curator_enabled:
        return None
    log.info("curator: nightly run at %s %s", settings.curator_time, settings.timezone)
    thread = threading.Thread(
        target=_loop, args=(threading.Event(), lambda: datetime.now(UTC)), daemon=True, name="curator"
    )
    thread.start()
    return thread
