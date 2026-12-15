"""0.3.0: the same link saved again creates no new save (app/saves.py insert_link), several
screenshots of the same page in a row end as one (app/dedupe.py), and the one-time merge of
duplicates from before (app/merge_duplicates.py)."""

import threading
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import dedupe, merge_duplicates, saves
from tests.conftest import CAPTURE_TOKEN

AUTH = {"Authorization": f"Bearer {CAPTURE_TOKEN}"}


@pytest.fixture(autouse=True)
def processed_ids(monkeypatch: pytest.MonkeyPatch) -> list:
    """Background processing replaced by a list of ids (as in tests/test_capture.py)."""
    calls: list = []
    monkeypatch.setattr("app.processing.process_save", lambda save_id: calls.append(save_id))
    return calls


def link_count(conn: psycopg.Connection) -> int:
    row = conn.execute("SELECT count(*) FROM saves WHERE source_type = 'link'").fetchone()
    assert row is not None
    return row[0]


def capture(client: TestClient, url: str) -> str:
    response = client.post("/capture", json={"url": url}, headers=AUTH)
    assert response.status_code == 202
    return response.json()["id"]


# --- the same link again: no new save -----------------------------------------------------


def test_ten_sam_link_drugi_raz_to_ten_sam_zapis(
    client: TestClient, db_conn: psycopg.Connection, processed_ids: list
) -> None:
    first = capture(client, "https://aplikacja-przyklad.pl/")
    second = capture(client, "https://aplikacja-przyklad.pl/")

    assert first == second
    assert link_count(db_conn) == 1
    assert len(processed_ids) == 1  # the repeat is not processed again (no second model call)


@pytest.mark.parametrize(
    "variant",
    [
        "http://www.aplikacja-przyklad.pl",
        "https://aplikacja-przyklad.pl/?utm_source=newsletter",
        "https://aplikacja-przyklad.pl/#cena",
    ],
)
def test_warianty_adresu_to_ten_sam_zapis(client: TestClient, db_conn: psycopg.Connection, variant: str) -> None:
    first = capture(client, "https://aplikacja-przyklad.pl/")
    assert capture(client, variant) == first
    assert link_count(db_conn) == 1


def test_post_z_x_w_roznych_formach_to_ten_sam_zapis(client: TestClient, db_conn: psycopg.Connection) -> None:
    first = capture(client, "https://x.com/i/status/1800000000000000002")
    assert capture(client, "https://twitter.com/jan_kowalski/status/1800000000000000002?s=12&t=abc") == first
    assert link_count(db_conn) == 1


def test_rozne_linki_to_rozne_zapisy(client: TestClient, db_conn: psycopg.Connection) -> None:
    assert capture(client, "https://a.pl/jeden") != capture(client, "https://a.pl/dwa")
    assert link_count(db_conn) == 2


def test_link_z_bledem_zapisany_ponownie_idzie_do_przetworzenia(
    client: TestClient, db_conn: psycopg.Connection, processed_ids: list
) -> None:
    first = capture(client, "https://a.pl/artykul")
    db_conn.execute("UPDATE saves SET error = 'FetchError: HTTP 500' WHERE id = %s", (first,))

    assert capture(client, "https://a.pl/artykul") == first
    assert len(processed_ids) == 2  # saving it again is the retry
    row = db_conn.execute("SELECT error FROM saves WHERE id = %s", (first,)).fetchone()
    assert row == (None,)


def test_stary_link_bez_klucza_tez_jest_znaleziony(db_conn: psycopg.Connection) -> None:
    """Links saved before 0.3.0 have url_key NULL until the merge runs; insert_link finds them anyway."""
    old = uuid4()
    db_conn.execute(
        "INSERT INTO saves (id, source_type, url, processed_at) VALUES (%s, 'link', 'https://www.a.pl/x/', now())",
        (old,),
    )

    save_id, needs_processing = saves.insert_link(db_conn, "https://a.pl/x?utm_campaign=1")

    assert (save_id, needs_processing) == (old, False)
    assert link_count(db_conn) == 1
    row = db_conn.execute("SELECT url_key FROM saves WHERE id = %s", (old,)).fetchone()
    assert row == ("a.pl/x",)  # stored, so the next lookup uses the index


def test_ukryty_duplikat_nie_jest_zwracany(db_conn: psycopg.Connection) -> None:
    kept = uuid4()
    hidden = uuid4()
    db_conn.execute("INSERT INTO saves (id, source_type, url, created_at) VALUES (%s, 'link', 'https://a.pl/x', now())", (kept,))
    db_conn.execute(
        """INSERT INTO saves (id, source_type, url, created_at, duplicate_of)
           VALUES (%s, 'link', 'https://a.pl/x', now() - interval '1 day', %s)""",
        (hidden, kept),
    )
    assert saves.insert_link(db_conn, "https://a.pl/x")[0] == kept


def test_dwa_zapisy_naraz_daja_jeden_wiersz(database_url: str, db_conn: psycopg.Connection) -> None:
    """A double tap or the phone and the extension at the same moment: separate connections, as in
    production. The advisory lock makes the second one wait and find the first row."""
    barrier = threading.Barrier(6)
    ids: list[UUID] = []
    errors: list[BaseException] = []

    def save() -> None:
        try:
            with psycopg.connect(database_url) as conn:  # not autocommit, like app/db.py connect()
                barrier.wait()
                ids.append(saves.insert_link(conn, "https://a.pl/naraz")[0])
        except BaseException as error:  # noqa: BLE001 - reported by the assert below
            errors.append(error)

    threads = [threading.Thread(target=save) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(set(ids)) == 1
    assert link_count(db_conn) == 1


# --- several screenshots of the same page in a row -----------------------


def insert_screenshot(conn: psycopg.Connection, url: str | None, seconds_ago: int, processed: bool = True) -> UUID:
    save_id = uuid4()
    conn.execute(
        """INSERT INTO saves (id, source_type, title, summary, url, created_at, processed_at)
           VALUES (%s, 'screenshot', 'zrzut', '', %s, now() - make_interval(secs => %s),
                   CASE WHEN %s THEN now() END)""",
        (save_id, url, seconds_ago, processed),
    )
    return save_id


def no_embed(text: str) -> list[float]:
    raise AssertionError("screenshot repeats are matched by URL, not by the model")


def duplicate_of(conn: psycopg.Connection, save_id: UUID) -> UUID | None:
    row = conn.execute("SELECT duplicate_of FROM saves WHERE id = %s", (save_id,)).fetchone()
    assert row is not None
    return row[0]


POST = "https://x.com/autor_postu/status/1800000000000000001"


def test_trzy_zrzuty_tego_samego_posta_to_jeden_zapis(db_conn: psycopg.Connection) -> None:
    first = insert_screenshot(db_conn, POST, seconds_ago=6)
    second = insert_screenshot(db_conn, POST, seconds_ago=5)
    third = insert_screenshot(db_conn, POST + "?s=46", seconds_ago=0)

    for shot in (first, second, third):
        dedupe.link_duplicates(db_conn, shot, no_embed)

    assert duplicate_of(db_conn, first) is None
    assert duplicate_of(db_conn, second) == first
    assert duplicate_of(db_conn, third) == first


def test_zrzuty_w_odwrotnej_kolejnosci_przetwarzania(db_conn: psycopg.Connection) -> None:
    """The later screenshot can finish processing first; it still goes under the earlier one."""
    first = insert_screenshot(db_conn, POST, seconds_ago=6, processed=False)
    second = insert_screenshot(db_conn, POST, seconds_ago=0)

    dedupe.link_duplicates(db_conn, second, no_embed)
    db_conn.execute("UPDATE saves SET processed_at = now() WHERE id = %s", (first,))
    dedupe.link_duplicates(db_conn, first, no_embed)

    assert duplicate_of(db_conn, first) is None
    assert duplicate_of(db_conn, second) == first


def test_zrzut_trafia_pod_link_gdy_pierwszy_zrzut_juz_pod_nim(db_conn: psycopg.Connection) -> None:
    link = uuid4()
    db_conn.execute("INSERT INTO saves (id, source_type, url) VALUES (%s, 'link', %s)", (link, POST))
    first = insert_screenshot(db_conn, POST, seconds_ago=60)
    db_conn.execute("UPDATE saves SET duplicate_of = %s WHERE id = %s", (link, first))
    second = insert_screenshot(db_conn, POST, seconds_ago=0)

    assert dedupe.earlier_screenshot(db_conn, second) == link


def test_zrzuty_tej_samej_domeny_albo_po_dlugim_czasie_zostaja(db_conn: psycopg.Connection) -> None:
    a = insert_screenshot(db_conn, "https://x.com/", seconds_ago=30)
    b = insert_screenshot(db_conn, "https://x.com/", seconds_ago=0)
    c = insert_screenshot(db_conn, POST, seconds_ago=3600)
    d = insert_screenshot(db_conn, POST, seconds_ago=0)

    assert dedupe.earlier_screenshot(db_conn, b) is None  # a bare domain says nothing about the content
    assert dedupe.earlier_screenshot(db_conn, d) is None  # an hour later is a new look, not a double tap
    assert dedupe.earlier_screenshot(db_conn, a) is None and dedupe.earlier_screenshot(db_conn, c) is None


# --- the one-time merge of duplicates from before 0.3.0 ------------------------------------------


def insert_old(
    conn: psycopg.Connection,
    url: str,
    days_ago: int,
    *,
    source_type: str = "link",
    tags: list[str] | None = None,
    note: str | None = None,
    status: str = "nowy",
    error: str | None = None,
    processed: bool = True,
    remind_at: str | None = None,
) -> UUID:
    """A save as rows from before 0.3.0 look: no url_key."""
    save_id = uuid4()
    conn.execute(
        """INSERT INTO saves (id, source_type, url, title, tags, note, status, error, processed_at, remind_at, created_at)
           VALUES (%s, %s, %s, 'tytuł', %s, %s, %s, %s, CASE WHEN %s THEN now() END, %s,
                   now() - make_interval(days => %s))""",
        (save_id, source_type, url, tags or [], note, status, error, processed, remind_at, days_ago),
    )
    return save_id


def test_podglad_niczego_nie_zapisuje(db_conn: psycopg.Connection) -> None:
    a = insert_old(db_conn, "https://aplikacja-przyklad.pl/", days_ago=3)
    b = insert_old(db_conn, "https://aplikacja-przyklad.pl/", days_ago=2)

    groups = merge_duplicates.run(db_conn, apply=False)

    assert [(g.keep["id"], [h["id"] for h in g.hide]) for g in groups] == [(a, [b])]
    assert duplicate_of(db_conn, b) is None
    row = db_conn.execute("SELECT count(*) FROM saves WHERE url_key IS NOT NULL").fetchone()
    assert row == (0,)


def test_scalenie_zostawia_najstarszy_i_przenosi_dane(db_conn: psycopg.Connection) -> None:
    oldest = insert_old(db_conn, "https://aplikacja-przyklad.pl/", days_ago=3, tags=["mac"], note="kupić?")
    middle = insert_old(
        db_conn, "http://www.aplikacja-przyklad.pl", days_ago=2,
        tags=["mac", "narzędzie"], note="sprawdzone", status="wykorzystany", remind_at="2027-01-10",
    )
    newest = insert_old(db_conn, "https://aplikacja-przyklad.pl/?utm_source=x", days_ago=1, note="kupić?")
    other = insert_old(db_conn, "https://inna.pl/", days_ago=1)
    shot = insert_old(db_conn, "https://aplikacja-przyklad.pl/cennik", days_ago=1, source_type="screenshot")
    db_conn.execute("UPDATE saves SET duplicate_of = %s WHERE id = %s", (newest, shot))
    feed = db_conn.execute("INSERT INTO feeds (url) VALUES ('https://f.pl/rss') RETURNING id").fetchone()
    assert feed is not None
    db_conn.execute(
        "INSERT INTO feed_entries (feed_id, entry_key, url, title, save_id) VALUES (%s, 'k1', 'https://aplikacja-przyklad.pl/', 't', %s)",
        (feed[0], middle),
    )

    merge_duplicates.run(db_conn, apply=True)

    row = db_conn.execute("SELECT tags, note, status, remind_at::text, duplicate_of FROM saves WHERE id = %s", (oldest,)).fetchone()
    assert row == (["mac", "narzędzie"], "kupić?\n\nsprawdzone", "wykorzystany", "2027-01-10", None)
    assert duplicate_of(db_conn, middle) == oldest
    assert duplicate_of(db_conn, newest) == oldest
    assert duplicate_of(db_conn, shot) == oldest  # points straight at the visible save
    assert duplicate_of(db_conn, other) is None
    assert db_conn.execute("SELECT save_id FROM feed_entries").fetchone() == (oldest,)
    # nothing deleted: the hidden rows keep their own values
    assert db_conn.execute("SELECT count(*) FROM saves").fetchone() == (5,)
    assert db_conn.execute("SELECT note, status FROM saves WHERE id = %s", (middle,)).fetchone() == ("sprawdzone", "wykorzystany")
    # url_key filled, so new saves of this link find the kept one
    assert saves.insert_link(db_conn, "https://aplikacja-przyklad.pl")[0] == oldest
    # a second run finds nothing more
    assert merge_duplicates.run(db_conn, apply=True) == []


def test_scalenie_woli_przetworzony_bez_bledu(db_conn: psycopg.Connection) -> None:
    failed = insert_old(db_conn, "https://a.pl/x", days_ago=3, error="FetchError: HTTP 500", processed=False)
    good = insert_old(db_conn, "https://a.pl/x", days_ago=2)

    merge_duplicates.run(db_conn, apply=True)

    assert duplicate_of(db_conn, good) is None
    assert duplicate_of(db_conn, failed) == good


def test_scalenie_zrzutow_jednego_posta(db_conn: psycopg.Connection) -> None:
    first = insert_screenshot(db_conn, POST, seconds_ago=6)
    second = insert_screenshot(db_conn, POST, seconds_ago=5)
    later = insert_screenshot(db_conn, POST, seconds_ago=3 * 3600)  # earlier by hours: separate group

    merge_duplicates.run(db_conn, apply=True)

    assert duplicate_of(db_conn, later) is None
    assert duplicate_of(db_conn, first) is None
    assert duplicate_of(db_conn, second) == first


def test_schemat_wstaje_na_bazie_z_duplikatami(db_conn: psycopg.Connection) -> None:
    """db/schema.sql runs at every start: existing duplicates must not stop the service (no unique index)."""
    insert_old(db_conn, "https://a.pl/x", days_ago=2)
    insert_old(db_conn, "https://a.pl/x", days_ago=1)
    db_conn.execute("UPDATE saves SET url_key = 'a.pl/x'")

    from app import db

    db.apply_schema()
    db.apply_schema()

    assert link_count(db_conn) == 2


def test_komenda_podglad_i_apply(
    db_conn: psycopg.Connection, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    a = insert_old(db_conn, "https://aplikacja-przyklad.pl/", days_ago=3)
    b = insert_old(db_conn, "https://aplikacja-przyklad.pl/", days_ago=2)

    monkeypatch.setattr("sys.argv", ["merge_duplicates"])
    merge_duplicates.main()
    out = capsys.readouterr().out
    assert "to merge: 1 groups, 1 saves hidden" in out and "preview only" in out
    assert duplicate_of(db_conn, b) is None

    monkeypatch.setattr("sys.argv", ["merge_duplicates", "--apply"])
    merge_duplicates.main()
    assert "merged: 1 groups, 1 saves hidden" in capsys.readouterr().out
    assert duplicate_of(db_conn, b) == a


# --- page text from the browser on a repeat save (docs/dev/46-capture-page-text.md) ------------


def test_link_z_bledem_zapisany_ponownie_z_tekstem_strony_zapisuje_nowy_tekst(
    client: TestClient, db_conn: psycopg.Connection, processed_ids: list
) -> None:
    first = capture(client, "https://a.pl/zablokowany")
    db_conn.execute("UPDATE saves SET error = 'FetchError: HTTP 403' WHERE id = %s", (first,))

    body = {"url": "https://a.pl/zablokowany", "page_text": "Tekst z przeglądarki.", "title": "Zablokowany"}
    response = client.post("/capture", json=body, headers=AUTH)

    assert response.status_code == 202 and response.json()["id"] == first
    assert len(processed_ids) == 2
    row = db_conn.execute("SELECT error, page_text, title FROM saves WHERE id = %s", (first,)).fetchone()
    assert row == (None, "Tekst z przeglądarki.", "Zablokowany")


def test_ponowny_zapis_bez_tekstu_nie_kasuje_zapisanego_tekstu(db_conn: psycopg.Connection) -> None:
    save_id, _ = saves.insert_link(db_conn, "https://a.pl/b", page_text="pierwszy tekst", title="B")
    db_conn.execute("UPDATE saves SET error = 'FetchError: HTTP 403' WHERE id = %s", (save_id,))

    assert saves.insert_link(db_conn, "https://a.pl/b") == (save_id, True)
    row = db_conn.execute("SELECT error, page_text, title FROM saves WHERE id = %s", (save_id,)).fetchone()
    assert row == (None, "pierwszy tekst", "B")


def test_ponowny_zapis_przetworzonego_linku_nie_zmienia_tekstu(db_conn: psycopg.Connection) -> None:
    # A save that is processed (or still waiting) is left alone, as before: no new text, no processing.
    save_id, _ = saves.insert_link(db_conn, "https://a.pl/c")
    db_conn.execute("UPDATE saves SET processed_at = now(), page_text = 'pobrana strona' WHERE id = %s", (save_id,))

    assert saves.insert_link(db_conn, "https://a.pl/c", page_text="z przeglądarki") == (save_id, False)
    assert db_conn.execute("SELECT page_text FROM saves WHERE id = %s", (save_id,)).fetchone() == ("pobrana strona",)
