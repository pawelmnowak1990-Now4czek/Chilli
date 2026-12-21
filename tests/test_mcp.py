"""Step 6: the MCP server over HTTP, the way Claude connects to it (JSON-RPC under the secret address)."""

import json
import logging
import time
from collections.abc import Iterator
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import embeddings
from app.config import settings

TOOLS = {"search_saves", "get_save", "list_recent", "set_status", "list_projects", "upsert_project", "top_saves",
         "from_archive", "remind_save", "due_reminders",
         "add_feed", "list_feeds", "set_feed_active", "feed_highlights", "save_feed_entry",
         "report_gap", "list_gaps", "resolve_gap", "list_topics", "get_topic", "list_failed_saves", "retry_save",
         "review_queue"}

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def mcp_client(database_url: str) -> Iterator[TestClient]:
    """One client for the whole file: the MCP session manager can be started only once per process
    (just like on the server, where the lifespan starts once)."""
    settings.database_url = database_url
    from app.main import app

    with TestClient(app) as client:  # `with` runs the lifespan (the MCP session manager)
        yield client


@pytest.fixture
def mcp(mcp_client: TestClient, db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(embeddings, "embed_query", lambda text: [0.1] * 384)
    return mcp_client


def rpc(client: TestClient, method: str, params: dict[str, Any] | None = None, path: str | None = None) -> Any:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    response = client.post(path or f"/mcp/{settings.mcp_secret}", headers=HEADERS, content=json.dumps(body))
    return response


def initialize(client: TestClient) -> None:
    response = rpc(client, "initialize", {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "1"},
    })
    assert response.status_code == 200, response.text


def test_lista_narzedzi(mcp: TestClient) -> None:
    initialize(mcp)
    response = rpc(mcp, "tools/list")
    assert response.status_code == 200, response.text
    names = {tool["name"] for tool in response.json()["result"]["tools"]}
    assert names == TOOLS


def test_wyszukiwanie_przez_mcp(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    db_conn.execute(
        """INSERT INTO saves (source_type, title, summary, content_text, embedding)
           VALUES ('link', 'Funkcje okna', 'SQL', 'ROW_NUMBER', %s::vector)""",
        ("[" + ",".join(["0.1"] * 384) + "]",),
    )
    initialize(mcp)
    response = rpc(mcp, "tools/call", {"name": "search_saves", "arguments": {"query": "ROW_NUMBER"}})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    assert result.get("isError") is not True, result
    assert "Funkcje okna" in json.dumps(result, ensure_ascii=False)


def test_failed_saves_over_mcp(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    """End to end over JSON-RPC; the retry itself is covered in tests/test_failed_saves.py."""
    save_id = db_conn.execute(
        "INSERT INTO saves (source_type, url, error) VALUES ('link', 'https://a.example/x', 'FetchError: HTTP 500')"
        " RETURNING id"
    ).fetchone()[0]
    initialize(mcp)
    listed = call(mcp, "list_failed_saves", {})
    assert listed.get("isError") is not True, listed
    assert str(save_id) in json.dumps(listed) and "HTTP 500" in json.dumps(listed)

    refused = call(mcp, "retry_save", {"save_id": "00000000-0000-0000-0000-000000000000"})
    assert refused.get("isError") is True
    assert "no save" in json.dumps(refused)


def test_review_queue_over_mcp(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    """End to end over JSON-RPC; the sections themselves are covered in tests/test_review.py."""
    initialize(mcp)
    queue = call(mcp, "review_queue", {"limit": 5})
    assert queue.get("isError") is not True, queue
    assert "nowy_older_than_14_days" in json.dumps(queue)

    refused = call(mcp, "review_queue", {"limit": 0})
    assert refused.get("isError") is True
    assert "limit must be at least 1" in json.dumps(refused)


def test_zly_sekret_to_404(mcp: TestClient) -> None:
    response = rpc(mcp, "tools/list", path="/mcp/zly-sekret")
    assert response.status_code == 404


def test_sekret_wyciety_z_logu_uvicorna() -> None:
    from app import main

    record = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "POST", f"/mcp/{settings.mcp_secret}", "1.1", 200), None,
    )
    main.HideSecretFilter().filter(record)
    assert settings.mcp_secret not in record.getMessage()
    assert "/mcp/***" in record.getMessage()


# --- Secret in the header (roadmap stage 1) ---


def header_rpc(client: TestClient, method: str, secret: str | None) -> Any:
    headers = dict(HEADERS)
    if secret is not None:
        headers["Authorization"] = f"Bearer {secret}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {}}
    return client.post("/mcp", headers=headers, content=json.dumps(body))


def test_sekret_w_naglowku_daje_dostep(mcp: TestClient) -> None:
    response = header_rpc(mcp, "tools/list", settings.mcp_secret)
    assert response.status_code == 200, response.text
    names = {tool["name"] for tool in response.json()["result"]["tools"]}
    assert names == TOOLS


def test_bez_naglowka_401(mcp: TestClient) -> None:
    assert header_rpc(mcp, "tools/list", None).status_code == 401


def test_zly_sekret_w_naglowku_401(mcp: TestClient) -> None:
    assert header_rpc(mcp, "tools/list", "zly-sekret").status_code == 401


def test_stary_adres_mozna_wylaczyc(mcp: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "mcp_secret_in_url", False)
    assert rpc(mcp, "tools/list").status_code == 404
    # the header keeps working
    assert header_rpc(mcp, "tools/list", settings.mcp_secret).status_code == 200


# --- Projects and usefulness rating (stage 3) ---


def call(client: TestClient, name: str, arguments: dict[str, Any]) -> Any:
    response = rpc(client, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()["result"]


def test_projekty_i_top_przez_mcp(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    initialize(mcp)
    result = call(mcp, "upsert_project", {"name": "Ogród", "description": "warzywnik na balkonie"})
    assert result.get("isError") is not True, result

    project_id = db_conn.execute("SELECT id FROM projects WHERE name = 'Ogród'").fetchone()[0]
    save_id = db_conn.execute(
        "INSERT INTO saves (source_type, title, processed_at) VALUES ('link', 'Pomidory w doniczce', now()) RETURNING id"
    ).fetchone()[0]
    db_conn.execute(
        "INSERT INTO save_projects (save_id, project_id, score, reason) VALUES (%s, %s, 8, 'odmiany')",
        (save_id, project_id),
    )

    listed = json.dumps(call(mcp, "list_projects", {}), ensure_ascii=False)
    assert "Ogród" in listed and "warzywnik" in listed

    top = call(mcp, "top_saves", {"project": "ogród"})
    assert top.get("isError") is not True, top
    assert "Pomidory w doniczce" in json.dumps(top, ensure_ascii=False)

    one = json.dumps(call(mcp, "get_save", {"save_id": str(save_id)}), ensure_ascii=False)
    assert "odmiany" in one


def test_top_dla_nieznanego_projektu_to_blad(mcp: TestClient) -> None:
    initialize(mcp)
    result = call(mcp, "top_saves", {"project": "nie ma takiego"})
    assert result.get("isError") is True


# --- Resurfacing (stage 4) ---


def test_przypomnienie_i_archiwum_przez_mcp(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    initialize(mcp)
    save_id = db_conn.execute(
        "INSERT INTO saves (source_type, title, processed_at) VALUES ('link', 'Kompostownik', now()) RETURNING id"
    ).fetchone()[0]

    set_result = call(mcp, "remind_save", {"save_id": str(save_id), "days": 0})
    assert set_result.get("isError") is not True, set_result
    # due today: we set it directly, because the tool counts upward from today
    db_conn.execute("UPDATE saves SET remind_at = current_date - 1 WHERE id = %s", (save_id,))
    assert "Kompostownik" in json.dumps(call(mcp, "due_reminders", {}), ensure_ascii=False)

    archive = call(mcp, "from_archive", {})
    assert archive.get("isError") is not True, archive

    bad = call(mcp, "remind_save", {"save_id": str(save_id), "days": -3})
    assert bad.get("isError") is True


def test_kanaly_przez_mcp(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    initialize(mcp)
    feed_id = db_conn.execute(
        "INSERT INTO feeds (url, title) VALUES ('https://b.pl/rss', 'Blog') RETURNING id"
    ).fetchone()[0]
    db_conn.execute(
        """INSERT INTO feed_entries (feed_id, entry_key, url, title, rated_at, best_score)
           VALUES (%s, 'a', 'https://b.pl/a', 'Okna w SQL', now(), 8)""",
        (feed_id,),
    )
    assert "Blog" in json.dumps(call(mcp, "list_feeds", {}), ensure_ascii=False)
    top = call(mcp, "feed_highlights", {})
    assert "Okna w SQL" in json.dumps(top, ensure_ascii=False)
    paused = call(mcp, "set_feed_active", {"url": "https://b.pl/rss", "active": False})
    assert paused.get("isError") is not True, paused


# --- Knowledge gaps (stage 7) ---


def test_braki_przez_mcp(mcp: TestClient, db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(embeddings, "embed_query", lambda text: [1.0] + [0.0] * 383)
    initialize(mcp)

    reported = call(mcp, "report_gap", {"question": "Kiedy siać pomidory?", "context": "plan ogrodu"})
    assert reported.get("isError") is not True, reported
    assert "Kiedy siać pomidory?" in json.dumps(call(mcp, "list_gaps", {}), ensure_ascii=False)

    gap_id = db_conn.execute("SELECT id FROM knowledge_gaps").fetchone()[0]
    resolved = call(mcp, "resolve_gap", {"gap_id": gap_id, "status": "dismissed"})
    assert resolved.get("isError") is not True, resolved
    assert db_conn.execute("SELECT status FROM knowledge_gaps").fetchone()[0] == "dismissed"

    bad = call(mcp, "report_gap", {"question": "q", "kind": "zły"})
    assert bad.get("isError") is True


# --- Reading and changing single saves ---


def insert_save(conn: psycopg.Connection, title: str) -> str:
    return str(conn.execute(
        """INSERT INTO saves (source_type, title, summary, content_text, processed_at)
           VALUES ('link', %s, 'summary', 'full text', now()) RETURNING id""",
        (title,),
    ).fetchone()[0])


def test_get_save_returns_the_save_with_project_ratings(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    save_id = insert_save(db_conn, "Window functions")
    project_id = db_conn.execute("INSERT INTO projects (name) VALUES ('Garden BI') RETURNING id").fetchone()[0]
    db_conn.execute("INSERT INTO save_projects (save_id, project_id, score, reason) VALUES (%s, %s, 8, 'SQL')",
                    (save_id, project_id))
    initialize(mcp)
    result = call(mcp, "get_save", {"save_id": save_id})
    assert result.get("isError") is not True, result
    text = json.dumps(result, ensure_ascii=False)
    assert "Window functions" in text and "Garden BI" in text


def test_get_save_of_an_unknown_id_is_an_error(mcp: TestClient) -> None:
    initialize(mcp)
    result = call(mcp, "get_save", {"save_id": "00000000-0000-0000-0000-000000000000"})
    assert result.get("isError") is True


def test_list_recent_filters_by_status(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    insert_save(db_conn, "Fresh one")
    used = insert_save(db_conn, "Used one")
    db_conn.execute("UPDATE saves SET status = 'wykorzystany' WHERE id = %s", (used,))
    initialize(mcp)
    text = json.dumps(call(mcp, "list_recent", {"status": "nowy"}), ensure_ascii=False)
    assert "Fresh one" in text and "Used one" not in text


def test_set_status_changes_status_and_note(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    save_id = insert_save(db_conn, "Useful")
    initialize(mcp)
    result = call(mcp, "set_status", {"save_id": save_id, "status": "wykorzystany", "note": "used in a report"})
    assert result.get("isError") is not True, result
    row = db_conn.execute("SELECT status, note FROM saves WHERE id = %s", (save_id,)).fetchone()
    assert row == ("wykorzystany", "used in a report")
    missing = call(mcp, "set_status", {"save_id": "00000000-0000-0000-0000-000000000000", "status": "archiwum"})
    assert missing.get("isError") is True


# --- Feed tools that start background work ---


def test_add_feed_stores_entries_and_rates_in_the_background(
    mcp: TestClient, db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import feeds

    rss = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>Data blog</title>
      <item><guid>a</guid><title>SQL tips</title><link>https://blog.example.com/a</link></item>
    </channel></rss>"""
    original = feeds.add_feed
    monkeypatch.setattr(feeds, "add_feed", lambda conn, url: original(conn, url, download=lambda u: rss))
    polled: list[int] = []
    monkeypatch.setattr(feeds, "poll_one_in_own_connection", polled.append)

    initialize(mcp)
    result = call(mcp, "add_feed", {"url": "https://blog.example.com/feed.xml"})
    assert result.get("isError") is not True, result
    feed_id = db_conn.execute("SELECT id FROM feeds WHERE title = 'Data blog'").fetchone()[0]
    assert db_conn.execute("SELECT count(*) FROM feed_entries WHERE feed_id = %s", (feed_id,)).fetchone()[0] == 1
    # The rating thread is started with the new feed's id (and returns at once here).
    for _ in range(50):
        if polled:
            break
        time.sleep(0.02)
    assert polled == [feed_id]


def test_save_feed_entry_creates_a_link_save_and_processes_it(
    mcp: TestClient, db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import processing

    feed_id = db_conn.execute("INSERT INTO feeds (url, title) VALUES ('https://b.example/rss', 'Blog') RETURNING id"
                              ).fetchone()[0]
    entry_id = db_conn.execute(
        "INSERT INTO feed_entries (feed_id, entry_key, url, title) VALUES (%s, 'a', 'https://b.example/a', 'Post')"
        " RETURNING id",
        (feed_id,),
    ).fetchone()[0]
    processed: list[Any] = []
    monkeypatch.setattr(processing, "process_save", processed.append)

    initialize(mcp)
    result = call(mcp, "save_feed_entry", {"entry_id": entry_id})
    assert result.get("isError") is not True, result
    save_id = db_conn.execute("SELECT save_id FROM feed_entries WHERE id = %s", (entry_id,)).fetchone()[0]
    assert db_conn.execute("SELECT source_type, url FROM saves WHERE id = %s", (save_id,)).fetchone() == (
        "link", "https://b.example/a")
    for _ in range(50):
        if processed:
            break
        time.sleep(0.02)
    assert processed == [save_id]
    assert call(mcp, "save_feed_entry", {"entry_id": 999999}).get("isError") is True

# --- Search filters (docs/dev/42-search-filters.md) ---


def insert_described(conn: psycopg.Connection, title: str, kind: str, days_ago: int = 0) -> str:
    return str(conn.execute(
        """INSERT INTO saves (source_type, title, summary, content_text, kind, tags, embedding, created_at, processed_at)
           VALUES ('link', %s, '', 'ROW_NUMBER', %s, '{sql}', %s::vector, now() - make_interval(days => %s), now())
           RETURNING id""",
        (title, kind, "[" + ",".join(["0.1"] * 384) + "]", days_ago),
    ).fetchone()[0])


def search_titles(client: TestClient, **filters: Any) -> list[str]:
    result = call(client, "search_saves", {"query": "ROW_NUMBER", **filters})
    assert result.get("isError") is not True, result
    return sorted(row["title"] for row in result["structuredContent"]["result"])


def test_search_filters_through_mcp(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    tool = insert_described(db_conn, "Fresh tool", "narzędzie", days_ago=2)
    old_tool = insert_described(db_conn, "Old tool", "narzędzie", days_ago=20)
    insert_described(db_conn, "Fresh article", "artykuł", days_ago=2)
    insert_described(db_conn, "Unrated tool", "narzędzie", days_ago=1)
    project_id = db_conn.execute("INSERT INTO projects (name) VALUES ('Garden BI') RETURNING id").fetchone()[0]
    for save_id in (tool, old_tool):
        db_conn.execute("INSERT INTO save_projects (save_id, project_id, score, reason) VALUES (%s, %s, 8, '')",
                        (save_id, project_id))
    initialize(mcp)

    assert search_titles(mcp) == ["Fresh article", "Fresh tool", "Old tool", "Unrated tool"]
    assert search_titles(mcp, kind="narzędzie") == ["Fresh tool", "Old tool", "Unrated tool"]
    assert search_titles(mcp, source_type="link", tag="SQL", status="nowy") == [
        "Fresh article", "Fresh tool", "Old tool", "Unrated tool"]
    assert search_titles(mcp, project="garden bi", min_score=8) == ["Fresh tool", "Old tool"]
    assert search_titles(mcp, days=7) == ["Fresh article", "Fresh tool", "Unrated tool"]
    assert search_titles(mcp, since="2000-01-01", until="2000-12-31") == []
    assert search_titles(mcp, kind="narzędzie", project="Garden BI", days=7) == ["Fresh tool"]


@pytest.mark.parametrize(
    ("filters", "message"),
    [({"kind": "tool"}, "unknown kind 'tool'"), ({"project": "nope"}, "no such project 'nope'")],
)
def test_search_with_a_bad_filter_is_an_error(mcp: TestClient, filters: dict[str, Any], message: str) -> None:
    initialize(mcp)
    result = call(mcp, "search_saves", {"query": "x", **filters})
    assert result.get("isError") is True
    assert message in json.dumps(result, ensure_ascii=False)


def test_search_description_lists_every_filter(mcp: TestClient) -> None:
    initialize(mcp)
    tools = rpc(mcp, "tools/list").json()["result"]["tools"]
    tool = next(t for t in tools if t["name"] == "search_saves")
    filters = ["status", "kind", "source_type", "tag", "project", "min_score", "days", "since", "until"]
    assert set(tool["inputSchema"]["properties"]) == {"query", "limit", *filters}
    for name in filters:
        assert f"{name}:" in tool["description"] or f"{name}," in tool["description"], name
    assert "narzędzie (tool)" in tool["description"]


# --- Search misses (stage 7c) ---


def test_search_misses_are_not_logged_by_default(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    initialize(mcp)
    call(mcp, "search_saves", {"query": "kubernetes ingress"})
    assert db_conn.execute("SELECT count(*) FROM search_misses").fetchone()[0] == 0


def test_search_miss_is_logged_when_enabled_without_the_query_in_logs(
    mcp: TestClient, db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(settings, "log_search_misses", True)
    initialize(mcp)
    with caplog.at_level(logging.DEBUG):
        result = call(mcp, "search_saves", {"query": "kubernetes ingress"})
    assert result.get("isError") is not True, result
    assert db_conn.execute("SELECT query FROM search_misses").fetchall() == [("kubernetes ingress",)]
    assert "kubernetes ingress" not in caplog.text


def test_a_failing_miss_log_never_breaks_search(
    mcp: TestClient, db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app import search_misses

    def broken(*args: Any) -> bool:
        raise RuntimeError("disk full")

    monkeypatch.setattr(settings, "log_search_misses", True)
    monkeypatch.setattr(search_misses, "log_if_miss", broken)
    db_conn.execute("INSERT INTO saves (source_type, title, summary, content_text) VALUES ('link', 'Ingress notes', '', '')")
    initialize(mcp)
    result = call(mcp, "search_saves", {"query": "ingress"})
    assert result.get("isError") is not True, result
    assert "Ingress notes" in json.dumps(result)


# --- Topic notes (stage 7c) ---


def test_topics_through_mcp(mcp: TestClient, db_conn: psycopg.Connection) -> None:
    from app import topics

    save_id = str(db_conn.execute(
        "INSERT INTO saves (source_type, title, summary, content_text) VALUES ('link', 'Tomatoes in pots', '', '')"
        " RETURNING id"
    ).fetchone()[0])
    garden = topics.create_topic(db_conn, "Balcony garden")
    topics.add_saves(db_conn, garden, [save_id])
    db_conn.execute("UPDATE topics SET note = 'Water daily.', curated_at = now()")
    initialize(mcp)

    assert "Balcony garden" in json.dumps(call(mcp, "list_topics", {}))
    topic = call(mcp, "get_topic", {"name": "balcony GARDEN"})
    assert topic.get("isError") is not True, topic
    text = json.dumps(topic)
    assert "Water daily." in text and "Tomatoes in pots" in text
    assert call(mcp, "get_topic", {"name": "nope"}).get("isError") is True
    assert "Balcony garden" in json.dumps(call(mcp, "get_save", {"save_id": save_id}))


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        ("set_status", {"save_id": "00000000-0000-0000-0000-000000000000", "status": "done"}, "unknown status 'done'"),
        ("get_save", {"save_id": "00000000-0000-0000-0000-000000000000"}, "no save 0000"),
        ("list_recent", {"status": "new"}, "unknown status 'new'"),
        ("top_saves", {"project": "Nope"}, "no such project 'Nope'"),
        ("report_gap", {"question": "x", "kind": "odd"}, "kind must be one of"),
        ("resolve_gap", {"gap_id": 999, "status": "closed"}, "no gap 999"),
        ("save_feed_entry", {"entry_id": 999}, "no entry 999"),
        ("remind_save", {"save_id": "00000000-0000-0000-0000-000000000000", "days": 999}, "days must be between"),
        ("get_topic", {"name": "Nope"}, "no topic 'Nope'"),
    ],
)
def test_the_reason_of_an_error_reaches_the_assistant(
    mcp: TestClient, tool: str, arguments: dict[str, Any], message: str
) -> None:
    """The SDK hides the text of ordinary exceptions; without the reason an assistant cannot fix its call."""
    initialize(mcp)
    result = rpc(mcp, "tools/call", {"name": tool, "arguments": arguments}).json()["result"]
    assert result["isError"] is True
    assert message in result["content"][0]["text"]


def test_a_page_that_is_not_a_feed_says_so(mcp: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import feeds

    def refuse(conn: object, url: str) -> None:
        raise feeds.FeedError(f"not an RSS/Atom feed: {url}")

    monkeypatch.setattr(feeds, "add_feed", refuse)
    initialize(mcp)
    result = rpc(mcp, "tools/call", {"name": "add_feed", "arguments": {"url": "https://a.pl"}}).json()["result"]
    assert result["isError"] is True and "not an RSS/Atom feed" in result["content"][0]["text"]
