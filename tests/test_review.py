"""The review queue: what waits for the owner's decision (app/review.py, docs/dev/45-review-queue.md)."""

from datetime import date, timedelta
from uuid import UUID

import anyio
import psycopg
import pytest

from app import mcp_server, projects, recall, review
from app.config import settings
from app.relevance import Rating
from tests.test_projects import add_processed_save, add_project


def saved(conn: psycopg.Connection, title: str, days_ago: int, score: int | None = None,
          project_id: int | None = None, **columns: object) -> UUID:
    """A processed save made at noon local time `days_ago` days ago, optionally rated for a project.
    Noon keeps the local date exact whatever the server's clock and daylight saving do."""
    save_id = add_processed_save(conn, title, **columns)
    conn.execute(
        """UPDATE saves SET created_at = ((%s::date - %s)::timestamp + interval '12 hours') AT TIME ZONE %s
           WHERE id = %s""",
        (today(conn), days_ago, settings.timezone, save_id),
    )
    if score is not None:
        assert project_id is not None
        projects.store_ratings(conn, save_id, [Rating(project_id=project_id, score=score, reason="r")])
    return save_id


def today(conn: psycopg.Connection) -> date:
    return recall.local_today(conn)


def titles(rows: list[dict]) -> list[str]:
    return [row["title"] for row in rows]


def stale_titles(conn: psycopg.Connection) -> list[str]:
    return titles(review.stale_saves(conn, limit=50))


def add_gap(conn: psycopg.Connection, question: str, status: str, closed_by: UUID | None = None) -> int:
    row = conn.execute(
        "INSERT INTO knowledge_gaps (question, status, closed_by) VALUES (%s, %s, %s) RETURNING id",
        (question, status, closed_by),
    ).fetchone()
    assert row is not None
    return row[0]


@pytest.fixture
def garden(db_conn: psycopg.Connection) -> int:
    return add_project(db_conn, "Garden")


# --- empty state ---


def test_empty_queue(db_conn: psycopg.Connection) -> None:
    queue = review.review_queue(db_conn)
    assert queue == {
        "candidate_gaps": [], "due_reminders": [], "stale_saves": [], "failed_saves": [],
        "counts": {"candidate_gaps": 0, "due_reminders": 0, "stale_saves": 0, "failed_saves": 0,
                   "nowy_older_than_14_days": 0},
    }


# --- stale saves ---


def test_stale_saves_best_score_first_then_oldest(db_conn: psycopg.Connection, garden: int) -> None:
    saved(db_conn, "eight, older", 30, 8, garden)
    saved(db_conn, "eight, newer", 20, 8, garden)
    saved(db_conn, "ten", 15, 10, garden)

    rows = review.stale_saves(db_conn)

    assert titles(rows) == ["ten", "eight, older", "eight, newer"]
    assert rows[0]["usefulness"] == 10 and rows[0]["age_days"] == 15
    assert rows[0]["projects"] == [{"project": "Garden", "score": 10, "reason": "r"}]


def test_stale_boundary_14_days(db_conn: psycopg.Connection, garden: int) -> None:
    saved(db_conn, "14 days", 14, 9, garden)
    saved(db_conn, "13 days", 13, 9, garden)
    assert stale_titles(db_conn) == ["14 days"]


def test_stale_boundary_score_7(db_conn: psycopg.Connection, garden: int) -> None:
    saved(db_conn, "seven", 20, 7, garden)
    saved(db_conn, "six", 20, 6, garden)
    saved(db_conn, "unrated", 20)
    assert stale_titles(db_conn) == ["seven"]


def test_stale_uses_the_best_score_among_active_projects(db_conn: psycopg.Connection, garden: int) -> None:
    done = add_project(db_conn, "Finished")
    projects.upsert_project(db_conn, "Finished", active=False)
    saved(db_conn, "only finished project", 20, 9, done)
    both = saved(db_conn, "low here, high in finished", 20, 5, garden)
    projects.store_ratings(db_conn, both, [Rating(project_id=done, score=10, reason="r")])
    assert stale_titles(db_conn) == []


def test_stale_skips_decided_duplicate_own_site_and_reminded(db_conn: psycopg.Connection) -> None:
    app_project = projects.upsert_project(db_conn, "App", own_sites=["myapp.com"])["id"]
    kept = saved(db_conn, "kept", 20, 8, app_project, url="https://other.example/a")
    saved(db_conn, "hidden duplicate", 20, 9, app_project, duplicate_of=kept)
    saved(db_conn, "own site", 20, 9, app_project, url="https://www.myapp.com/changelog")
    saved(db_conn, "reviewed", 20, 9, app_project, status="przejrzany")
    saved(db_conn, "remind later", 20, 9, app_project, remind_at=today(db_conn) + timedelta(days=3))
    assert stale_titles(db_conn) == ["kept"]


def test_stale_respects_limit(db_conn: psycopg.Connection, garden: int) -> None:
    for days in (15, 16, 17):
        saved(db_conn, f"{days} days", days, 8, garden)
    assert len(review.stale_saves(db_conn, limit=2)) == 2


# --- the other sections come from existing functions ---


def test_candidate_gaps_only(db_conn: psycopg.Connection) -> None:
    answer = saved(db_conn, "seed calendar", 1)
    candidate = add_gap(db_conn, "when to sow tomatoes", "candidate", closed_by=answer)
    add_gap(db_conn, "open question", "open")
    add_gap(db_conn, "closed question", "closed", closed_by=answer)

    queue = review.review_queue(db_conn)

    assert [gap["id"] for gap in queue["candidate_gaps"]] == [candidate]
    assert queue["candidate_gaps"][0]["closed_by_title"] == "seed calendar"
    assert queue["counts"]["candidate_gaps"] == 1


def test_due_reminders(db_conn: psycopg.Connection) -> None:
    now = today(db_conn)
    saved(db_conn, "due", 3, remind_at=now)
    saved(db_conn, "future", 3, remind_at=now + timedelta(days=1))

    queue = review.review_queue(db_conn)

    assert titles(queue["due_reminders"]) == ["due"]
    assert queue["counts"]["due_reminders"] == 1


def test_failed_saves(db_conn: psycopg.Connection) -> None:
    broken = saved(db_conn, "broken", 1, error="FetchError: HTTP 500")
    saved(db_conn, "broken duplicate", 1, error="boom", duplicate_of=broken)

    queue = review.review_queue(db_conn)

    assert [row["id"] for row in queue["failed_saves"]] == [str(broken)]
    assert queue["failed_saves"][0]["error"] == "FetchError: HTTP 500"
    assert queue["counts"]["failed_saves"] == 1


# --- counts ---


def test_counts_are_totals_beyond_the_limit(db_conn: psycopg.Connection, garden: int) -> None:
    now = today(db_conn)
    for days in (15, 16, 17):
        saved(db_conn, f"stale {days}", days, 8, garden)
    saved(db_conn, "old but unrated", 30)
    saved(db_conn, "old but low", 30, 3, garden)
    saved(db_conn, "old but reviewed", 30, status="przejrzany")
    saved(db_conn, "fresh", 2, 9, garden)
    kept = saved(db_conn, "kept", 40)
    saved(db_conn, "old hidden duplicate", 40, duplicate_of=kept)
    for number in range(2):
        saved(db_conn, f"failed {number}", 1, error="boom")
        saved(db_conn, f"due {number}", 1, remind_at=now)
        add_gap(db_conn, f"gap {number}", "candidate")

    queue = review.review_queue(db_conn, limit=1)

    assert [len(queue[section]) for section in ("candidate_gaps", "due_reminders", "stale_saves", "failed_saves")] \
        == [1, 1, 1, 1]
    assert queue["counts"] == {
        "candidate_gaps": 2, "due_reminders": 2, "stale_saves": 3, "failed_saves": 2,
        # 3 stale + unrated + low + kept; not reviewed, fresh or the hidden duplicate
        "nowy_older_than_14_days": 6,
    }


# --- the MCP tool ---


def test_mcp_tool_caps_the_limit(db_conn: psycopg.Connection, garden: int) -> None:
    for days in range(15, 15 + 55):
        saved(db_conn, f"{days} days", days, 8, garden)
    queue = anyio.run(mcp_server.review_queue, 500)
    assert len(queue["stale_saves"]) == 50
    assert queue["counts"]["stale_saves"] == 55
