"""The nightly curator (stage 7d): slots across time zones and clock changes, restarts, idle nights,
runs by hand, killed runs, catch-up after downtime, the lock between two runs, and the thread itself."""

import threading
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import psycopg
import pytest

from app import curator, curator_schedule
from app.config import settings
from app.curator_schedule import check_once, last_slot
from tests.test_curator import FakeModel, by_prefix, garden_and_sql, insert_save, run

WARSAW = ZoneInfo("Europe/Warsaw")


def utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


# --- Slots -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        ("2027-01-15 02:31", "2027-01-15 02:30"),  # 03:31 in Warsaw (winter, UTC+1): today's slot
        ("2027-01-15 02:29", "2027-01-14 02:30"),  # 03:29: not yet, so yesterday's
        ("2027-07-15 01:30", "2027-07-15 01:30"),  # summer (UTC+2): the same 03:30 is an hour earlier in UTC
        ("2027-01-15 23:30", "2027-01-15 02:30"),  # 00:30 next day in Warsaw is still after the 15th's slot
    ],
)
def test_last_slot_is_the_latest_local_0330(now: str, expected: str) -> None:
    assert last_slot(utc(now), time(3, 30), WARSAW) == utc(expected)


def test_clocks_going_forward_skip_no_night() -> None:
    # 28.03.2027: at 02:00 the clock jumps to 03:00, so 02:30 does not exist that night.
    at = time(2, 30)
    slots = {last_slot(utc("2027-03-27 12:00") + timedelta(minutes=10 * n), at, WARSAW) for n in range(6 * 48)}
    assert len(slots) == 3                                      # 27th, 28th, 29th: none skipped
    assert utc("2027-03-28 01:30") in slots                     # runs at 03:30 summer time that night


def test_clocks_going_back_run_the_night_once() -> None:
    # 31.10.2027: 02:00-03:00 happens twice. Every ten minutes of that night sees the same, first slot.
    at = time(2, 30)
    night = [utc("2027-10-31 00:30") + timedelta(minutes=10 * n) for n in range(18)]
    assert {last_slot(moment, at, WARSAW) for moment in night} == {utc("2027-10-31 00:30")}


def test_utc_zone() -> None:
    assert last_slot(utc("2027-05-01 03:29"), time(3, 30), ZoneInfo("UTC")) == utc("2027-04-30 03:30")


# --- One check against the database ----------------------------------------------------------------


@pytest.fixture
def an_hour_ago(monkeypatch: pytest.MonkeyPatch) -> datetime:
    """Sets CURATOR_TIME to an hour ago on the local clock and returns that slot (in UTC)."""
    local = datetime.now(UTC).astimezone(WARSAW) - timedelta(hours=1)
    monkeypatch.setattr(settings, "timezone", "Europe/Warsaw")
    monkeypatch.setattr(settings, "curator_time", local.strftime("%H:%M"))
    return last_slot(datetime.now(UTC), settings.curator_clock(), WARSAW)


def garden_run() -> curator.RunReport:
    return run(FakeModel(group=by_prefix(Garden="Balcony garden", SQL="Analytical SQL")))


def run_count(conn: psycopg.Connection) -> int:
    return conn.execute("SELECT count(*) FROM curator_runs").fetchone()[0]


def no_run() -> curator.RunReport:
    pytest.fail("the curator ran")


def test_idle_night_costs_nothing_and_survives_a_restart(db_conn: psycopg.Connection, an_hour_ago: datetime) -> None:
    now = datetime.now(UTC)
    assert check_once(now, no_run) == "nothing to do"
    assert run_count(db_conn) == 0
    # A save arrives during the day and the service restarts: the night is handled, nothing runs now.
    garden_and_sql(db_conn)
    assert check_once(now + timedelta(minutes=5), no_run) == "not due"
    # The next night has work.
    assert check_once(now + timedelta(days=1), garden_run) == "ran"
    assert run_count(db_conn) == 1


def test_a_night_with_work_runs_once(db_conn: psycopg.Connection, an_hour_ago: datetime) -> None:
    garden_and_sql(db_conn)
    now = datetime.now(UTC)
    assert check_once(now, garden_run) == "ran"
    insert_save(db_conn, "Garden compost")  # new work during the day waits for the next night
    assert check_once(now + timedelta(minutes=5), no_run) == "not due"
    assert run_count(db_conn) == 1
    assert db_conn.execute("SELECT error FROM curator_runs").fetchone()[0] is None


def test_a_run_by_hand_after_the_slot_covers_the_night(db_conn: psycopg.Connection, an_hour_ago: datetime) -> None:
    garden_and_sql(db_conn)
    garden_run()
    insert_save(db_conn, "Garden compost")
    assert check_once(datetime.now(UTC), no_run) == "not due"


def test_a_killed_run_is_not_retried_until_the_next_night(db_conn: psycopg.Connection, an_hour_ago: datetime) -> None:
    garden_and_sql(db_conn)
    db_conn.execute("INSERT INTO curator_runs (started_at) VALUES (%s)", (an_hour_ago + timedelta(minutes=1),))
    now = datetime.now(UTC)
    assert check_once(now, no_run) == "not due"
    assert check_once(now + timedelta(days=1), garden_run) == "ran"


def test_downtime_over_several_nights_catches_up_once(db_conn: psycopg.Connection, an_hour_ago: datetime) -> None:
    garden_and_sql(db_conn)
    db_conn.execute("INSERT INTO curator_schedule (checked_slot) VALUES (%s)", (an_hour_ago - timedelta(days=3),))
    now = datetime.now(UTC)
    assert check_once(now, garden_run) == "ran"
    assert check_once(now + timedelta(minutes=5), no_run) == "not due"
    assert run_count(db_conn) == 1


def test_a_failed_run_is_not_retried_in_a_loop(db_conn: psycopg.Connection, an_hour_ago: datetime) -> None:
    garden_and_sql(db_conn)

    def broken() -> curator.RunReport:
        raise RuntimeError("no provider")

    now = datetime.now(UTC)
    assert check_once(now, broken) == "failed"
    assert check_once(now + timedelta(minutes=5), no_run) == "not due"


def test_the_lock_keeps_two_runs_apart(db_conn: psycopg.Connection, database_url: str, an_hour_ago: datetime) -> None:
    garden_and_sql(db_conn)
    with psycopg.connect(database_url, autocommit=True) as other:
        other.execute("SELECT pg_advisory_lock(%s)", (curator.LOCK_KEY,))  # a run by hand holds the lock
        with pytest.raises(curator.CuratorBusy):
            garden_run()
        assert check_once(datetime.now(UTC), garden_run) == "busy"
    assert run_count(db_conn) == 0
    garden_run()  # the lock is free again once the other connection is gone
    assert run_count(db_conn) == 1


def test_cli_apply_reports_a_busy_lock(db_conn: psycopg.Connection, database_url: str, monkeypatch: pytest.MonkeyPatch,
                                       capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(curator, "_provider_and_model", lambda: (FakeModel(), "fake-model"))
    with psycopg.connect(database_url, autocommit=True) as other:
        other.execute("SELECT pg_advisory_lock(%s)", (curator.LOCK_KEY,))
        with pytest.raises(SystemExit) as stop:
            curator.main(["--apply"])
    assert stop.value.code == 1
    assert "another curator run is in progress" in capsys.readouterr().out


# --- What counts as work ---------------------------------------------------------------------------


def test_has_work(db_conn: psycopg.Connection) -> None:
    assert not curator.has_work(db_conn, min_saves=3)
    insert_save(db_conn, "Garden tomatoes")
    insert_save(db_conn, "Garden basil")
    assert not curator.has_work(db_conn, min_saves=3)  # two saves cannot start a topic yet
    insert_save(db_conn, "Garden watering")
    assert curator.has_work(db_conn, min_saves=3)
    garden_and_sql(db_conn)
    run(FakeModel(group=by_prefix(Garden="Balcony garden")))  # SQL saves fit no topic: offered, left alone
    assert not curator.has_work(db_conn, min_saves=3)  # offering them again alone would cost a call for nothing
    insert_save(db_conn, "Mechanical keyboard deal")
    assert curator.has_work(db_conn, min_saves=3)  # a new save may fit an existing topic


def test_has_work_sees_topics_with_new_saves_and_repeated_misses(db_conn: psycopg.Connection) -> None:
    garden_and_sql(db_conn)
    run(FakeModel(group=by_prefix(Garden="Balcony garden", SQL="Analytical SQL")))
    assert not curator.has_work(db_conn, min_saves=3)
    vector = "[" + ",".join(["0"] * 383 + ["1"]) + "]"
    db_conn.execute("INSERT INTO search_misses (query, embedding) VALUES ('ingress', %s::vector), ('ingress?', %s::vector)",
                    (vector, vector))
    assert curator.has_work(db_conn, min_saves=3)
    db_conn.execute("DELETE FROM search_misses")
    topic_id = db_conn.execute("SELECT id FROM topics LIMIT 1").fetchone()[0]
    db_conn.execute("UPDATE topics SET curated_at = now() - interval '1 day' WHERE id = %s", (topic_id,))
    db_conn.execute("UPDATE topic_saves SET added_at = now() WHERE topic_id = %s", (topic_id,))
    assert curator.has_work(db_conn, min_saves=3)


def test_a_locked_topic_with_new_saves_is_handled_in_one_run(db_conn: psycopg.Connection) -> None:
    garden_and_sql(db_conn)
    run(FakeModel(group=by_prefix(Garden="Balcony garden", SQL="Analytical SQL")))
    db_conn.execute("UPDATE topics SET locked = true WHERE lower(name) = 'balcony garden'")
    insert_save(db_conn, "Garden compost")
    run(FakeModel(group=by_prefix(Garden="Balcony garden")))
    assert not curator.has_work(db_conn, min_saves=3)  # the next night is idle, not another run


# --- The thread ------------------------------------------------------------------------------------


def test_disabled_starts_no_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "curator_enabled", False)
    assert curator_schedule.start_background_schedule() is None


def test_enabled_starts_the_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[threading.Event] = []
    monkeypatch.setattr(settings, "curator_enabled", True)
    monkeypatch.setattr(curator_schedule, "_loop", lambda stop, clock: seen.append(stop))
    thread = curator_schedule.start_background_schedule()
    assert thread is not None and thread.daemon and thread.name == "curator"
    thread.join(timeout=5)
    assert len(seen) == 1


def test_loop_checks_until_stopped_and_survives_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(curator_schedule, "FIRST_CHECK_SECONDS", 0)
    monkeypatch.setattr(curator_schedule, "CHECK_EVERY_SECONDS", 0)
    stop = threading.Event()
    calls: list[datetime] = []

    def fake_check(now: datetime, start_run: object) -> str:
        calls.append(now)
        if len(calls) == 1:
            raise RuntimeError("database down")  # logged; the loop goes on
        stop.set()
        return "not due"

    monkeypatch.setattr(curator_schedule, "check_once", fake_check)
    curator_schedule._loop(stop, lambda: utc("2027-01-01 00:00"))
    assert len(calls) == 2


def test_loop_stopped_before_the_first_check(monkeypatch: pytest.MonkeyPatch) -> None:
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(curator_schedule, "check_once", lambda *a: pytest.fail("checked"))
    curator_schedule._loop(stop, lambda: utc("2027-01-01 00:00"))


def test_start_run_uses_the_configured_provider_and_limit(db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    garden_and_sql(db_conn)
    model = FakeModel(group=by_prefix(Garden="Balcony garden"))
    monkeypatch.setattr(curator, "_provider_and_model", lambda: (model, "fake-model"))
    monkeypatch.setattr("app.embeddings.embed_query", lambda text: [0.0] * 383 + [1.0])
    monkeypatch.setattr(settings, "curator_max_topics", 1)
    report = curator_schedule._start_run()
    assert report.llm_calls == 1 and model.calls == ["Grouping"]
