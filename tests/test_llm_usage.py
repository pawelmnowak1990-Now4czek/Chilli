"""The model call counter (app/llm_usage.py): every call through get_provider is counted per day
and source, failed calls too, and a broken database never breaks the model call."""

from datetime import timedelta
from typing import Any

import psycopg
import pytest
from pydantic import BaseModel

from app import curator, doctor, feeds, llm_usage, relevance
from app.config import settings
from app.doctor import OK, WARN
from app.llm import LLMError, TextPart, factory
from app.relevance import Project


class Answer(BaseModel):
    ok: bool


class FakeProvider:
    """Answers every call, or raises `error` when given one."""

    def __init__(self, answer: BaseModel | None = None, error: Exception | None = None) -> None:
        self.answer = answer
        self.error = error
        self.calls = 0

    def parse(self, **kwargs: Any) -> Any:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.answer


def call(provider: Any) -> Any:
    return provider.parse(system="s", content=[TextPart("x")], schema=Answer, max_tokens=10, model="m")


def counted(conn: psycopg.Connection) -> list[tuple[str, int, int]]:
    return conn.execute("SELECT source, calls, failed FROM llm_calls ORDER BY source").fetchall()


def test_calls_are_counted_per_source_and_day(db_conn: psycopg.Connection) -> None:
    inner = FakeProvider(Answer(ok=True))
    rss = llm_usage.CountingProvider(inner, "rss")
    assert call(rss) == Answer(ok=True)
    call(rss)
    call(llm_usage.CountingProvider(inner, "curator"))

    assert inner.calls == 3
    assert counted(db_conn) == [("curator", 1, 0), ("rss", 2, 0)]
    assert db_conn.execute("SELECT DISTINCT day FROM llm_calls").fetchall() == [(llm_usage.today(),)]


def test_failed_call_is_counted_and_re_raised(db_conn: psycopg.Connection) -> None:
    provider = llm_usage.CountingProvider(FakeProvider(error=LLMError("timeout")), "save")
    with pytest.raises(LLMError, match="timeout"):
        call(provider)
    call(llm_usage.CountingProvider(FakeProvider(Answer(ok=True)), "save"))
    assert counted(db_conn) == [("save", 2, 1)]


def test_database_error_while_counting_is_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "database_url", "postgresql://nobody@127.0.0.1:1/none")
    ok = llm_usage.CountingProvider(FakeProvider(Answer(ok=True)), "rss")
    assert call(ok) == Answer(ok=True)  # the answer comes back although nothing could be counted
    # A failing call still raises its own error, not the database one.
    failing = llm_usage.CountingProvider(FakeProvider(error=LLMError("refused")), "rss")
    with pytest.raises(LLMError, match="refused"):
        call(failing)


def test_today_is_the_owners_day(monkeypatch: pytest.MonkeyPatch) -> None:
    # Far apart time zones: at most one calendar day between them, and each matches its own zone.
    monkeypatch.setattr(settings, "timezone", "Pacific/Kiritimati")
    east = llm_usage.today()
    monkeypatch.setattr(settings, "timezone", "Pacific/Pago_Pago")
    west = llm_usage.today()
    assert east - west in (timedelta(days=1), timedelta(days=0))


def test_summary_covers_seven_days(db_conn: psycopg.Connection) -> None:
    today = llm_usage.today()
    rows = [
        (today, "rss", 10, 1),
        (today - timedelta(days=6), "rss", 5, 0),  # the oldest day still in
        (today - timedelta(days=7), "rss", 100, 0),  # one day too old
        (today, "save", 3, 0),
    ]
    for row in rows:
        db_conn.execute("INSERT INTO llm_calls (day, source, calls, failed) VALUES (%s, %s, %s, %s)", row)
    assert llm_usage.summary(db_conn) == [("rss", 15, 1), ("save", 3, 0)]


def test_callers_label_their_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    """Which source each part of Chilli asks for: saves, project ratings, RSS, curator, doctor."""
    asked: list[str] = []

    def fake_get_provider(source: str = "save") -> Any:
        asked.append(source)
        raise LLMError("stop here")

    monkeypatch.setattr(factory, "get_provider", fake_get_provider)
    project = [Project(id=1, name="P", description="d")]
    with pytest.raises(LLMError):
        relevance.rate_save("t", "s", [], "c", project)
    with pytest.raises(LLMError):
        feeds.rate_entry("t", "s", [], "c", project)
    with pytest.raises(LLMError):
        curator._provider_and_model()
    monkeypatch.setattr(doctor, "check_embeddings", lambda embed: doctor.Result(OK, "embedding model", "-"))
    results = doctor.run_all()
    assert asked == ["rating", "rss", "curator", "doctor"]
    assert any(r.name == "model call" and "stop here" in r.detail for r in results)


def test_feeds_rate_with_the_rss_source_by_default() -> None:
    assert feeds.rate_pending.__defaults__ == (None, feeds.rate_entry)
    assert feeds.poll_all.__defaults__ == (feeds.download, feeds.rate_entry)


def test_doctor_shows_calls_per_source(db_conn: psycopg.Connection, database_url: str) -> None:
    def connect() -> Any:
        return psycopg.connect(database_url)

    assert doctor.check_llm_usage(connect) == doctor.Result(OK, "model calls (7 days)", "none counted yet")
    today = llm_usage.today()
    db_conn.execute("INSERT INTO llm_calls VALUES (%s, 'rss', 40, 2), (%s, 'save', 7, 0)", (today, today))
    result = doctor.check_llm_usage(connect)
    assert result.status == OK
    assert result.detail == "47 in total: rss 40 (2 failed), save 7"


def test_doctor_usage_with_broken_database_only_warns() -> None:
    def broken() -> Any:
        raise psycopg.OperationalError("no route")

    result = doctor.check_llm_usage(broken)
    assert result.status == WARN
    assert "cannot read llm_calls" in result.detail
