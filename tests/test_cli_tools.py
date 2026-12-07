"""The one-off maintenance commands (`python -m app.<name>`): preview writes nothing, --apply writes,
and one failing save does not stop the rest.

Each command reads its arguments from sys.argv, so the tests set sys.argv and call main() directly.
The model, the network and the embedding are replaced; the database is the temporary test Postgres.
"""

import sys
from uuid import UUID, uuid4

import psycopg
import pytest

from app import dedupe, embeddings, fetch, processing, refetch, reprocess, rerate


def run_main(monkeypatch: pytest.MonkeyPatch, module: object, *args: str) -> None:
    monkeypatch.setattr(sys, "argv", ["python -m app.tool", *args])
    module.main()  # type: ignore[attr-defined]


def insert_processed(
    conn: psycopg.Connection,
    source_type: str = "link",
    url: str | None = None,
    content: str | None = "some content",
    title: str = "",
    rated: bool = False,
) -> UUID:
    save_id = uuid4()
    conn.execute(
        """INSERT INTO saves (id, source_type, url, title, summary, content_text, processed_at, rated_at)
           VALUES (%s, %s, %s, %s, '', %s, now(), CASE WHEN %s THEN now() END)""",
        (save_id, source_type, url, title, content, rated),
    )
    return save_id


# --- app.rerate ---------------------------------------------------------------------------------


def test_rerate_candidates_skip_rated_unprocessed_and_hidden_duplicates(db_conn: psycopg.Connection) -> None:
    unrated = insert_processed(db_conn)
    rated = insert_processed(db_conn, rated=True)
    hidden = insert_processed(db_conn, source_type="screenshot")
    db_conn.execute("UPDATE saves SET duplicate_of = %s WHERE id = %s", (unrated, hidden))
    db_conn.execute("INSERT INTO saves (id, source_type, url) VALUES (%s, 'link', 'https://example.com/new')",
                    (uuid4(),))

    assert rerate.find_candidates(db_conn) == [unrated]
    assert set(rerate.find_candidates(db_conn, everything=True)) == {unrated, rated}


def test_rerate_preview_calls_no_model(
    db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    insert_processed(db_conn)
    db_conn.execute("INSERT INTO projects (name, description, active) VALUES ('Chilli', 'kb', true)")

    def must_not_run(save_id: UUID) -> bool:
        raise AssertionError("preview must not call the model")

    monkeypatch.setattr(processing, "rate_and_store", must_not_run)
    run_main(monkeypatch, rerate)
    out = capsys.readouterr().out
    assert "active projects: 1, saves to rate: 1" in out
    assert "preview" in out


def test_rerate_apply_goes_on_after_a_failed_save(
    db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    first = insert_processed(db_conn)
    insert_processed(db_conn)
    called: list[UUID] = []

    def rate(save_id: UUID) -> bool:
        called.append(save_id)
        if save_id == first:
            raise RuntimeError("model down")
        return True

    monkeypatch.setattr(processing, "rate_and_store", rate)
    run_main(monkeypatch, rerate, "--apply")
    out = capsys.readouterr().out
    assert len(called) == 2
    assert "rated: 1, errors: 1" in out
    assert "RuntimeError: model down" in out


# --- app.reprocess ------------------------------------------------------------------------------


def test_reprocess_preview_lists_candidates_and_processes_nothing(
    db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    bare = insert_processed(db_conn, url="https://x.com/i/article/1", content="https://x.com/i/article/1")
    monkeypatch.setattr(reprocess, "reprocess", lambda save_id: pytest.fail("preview must not process"))
    run_main(monkeypatch, reprocess)
    out = capsys.readouterr().out
    assert str(bare) in out
    assert "to process: 1 (preview" in out


def test_reprocess_apply_with_ids_processes_only_those(
    db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    insert_processed(db_conn, url="https://x.com/i/article/1", content="https://x.com/i/article/1")
    chosen = insert_processed(db_conn, url="https://example.com/a", content="")
    done: list[UUID] = []

    def fake_reprocess(save_id: UUID) -> None:
        done.append(save_id)
        with psycopg.connect(db_conn.info.dsn, autocommit=True) as conn:
            conn.execute("UPDATE saves SET title = 'New title', content_text = 'full text' WHERE id = %s",
                         (save_id,))

    monkeypatch.setattr(reprocess, "reprocess", fake_reprocess)
    run_main(monkeypatch, reprocess, "--apply", str(chosen))
    assert done == [chosen]
    assert "New title" in capsys.readouterr().out


# --- app.refetch --------------------------------------------------------------------------------


def test_refetch_preview_writes_nothing(
    db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    link = insert_processed(db_conn, url="https://example.com/a", content="article text")
    insert_processed(db_conn, source_type="screenshot", url="https://example.com/post")
    monkeypatch.setattr(fetch, "fetch", lambda url: pytest.fail("preview must not fetch"))
    run_main(monkeypatch, refetch)
    out = capsys.readouterr().out
    assert "links to copy: 1, screenshots to fetch: 1" in out
    assert db_conn.execute("SELECT page_text FROM saves WHERE id = %s", (link,)).fetchone() == (None,)


def test_refetch_apply_copies_links_and_fetches_screenshots(
    db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    link = insert_processed(db_conn, url="https://example.com/a", content="article text")
    shot = insert_processed(db_conn, source_type="screenshot", url="https://example.com/post")
    # fetch_screenshot_pages took fetch.fetch as its default when the module was imported,
    # so the default itself is replaced here.
    monkeypatch.setattr(refetch.fetch_screenshot_pages, "__defaults__",
                        (lambda url: fetch.FetchedPage(text="the whole page"),))
    run_main(monkeypatch, refetch, "--apply")
    out = capsys.readouterr().out
    assert "links copied: 1" in out and "screenshots: fetched 1, failed 0" in out
    texts = dict(db_conn.execute("SELECT id, page_text FROM saves").fetchall())
    assert texts == {link: "article text", shot: "the whole page"}


# --- app.dedupe ---------------------------------------------------------------------------------


def duplicate_of(conn: psycopg.Connection, save_id: UUID) -> UUID | None:
    row = conn.execute("SELECT duplicate_of FROM saves WHERE id = %s", (save_id,)).fetchone()
    assert row is not None
    return row[0]


@pytest.mark.parametrize("apply", [False, True])
def test_dedupe_merges_only_with_apply(
    db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], apply: bool
) -> None:
    # The same address (tracking parameters aside) merges a screenshot with a link regardless of time.
    shot = insert_processed(db_conn, source_type="screenshot", url="https://example.com/post?utm_source=x",
                            title="Post")
    link = insert_processed(db_conn, url="https://example.com/post", title="Post")
    monkeypatch.setattr(embeddings, "embed_passage", lambda text: [0.1] * 384)

    run_main(monkeypatch, dedupe, *(["--apply"] if apply else []))
    out = capsys.readouterr().out
    assert ("merged: 1" if apply else "to merge: 1") in out
    assert duplicate_of(db_conn, shot) == (link if apply else None)
