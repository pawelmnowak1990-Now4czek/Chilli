"""0.3.0: a post from X saved with its content, not only its caption. The network is replaced.

Shapes copied from real fxtwitter and vxtwitter answers (12.2026); texts made up.
"""

from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
import pytest
from PIL import Image

from app import fetch, processing, saves
from app.config import settings
from app.link_analysis import LinkAnalysis
from app.vision import SaveAnalysis

AUTHOR = {"name": "Jan Kowalski", "screen_name": "jan_kowalski"}
PHOTO = "https://pbs.twimg.com/media/AbCdEf123.jpg?name=orig"

# A self-reply whose content is in the attached photo.
REPLY = {
    "text": "a tutaj prompt",
    "author": AUTHOR,
    "replying_to": "jan_kowalski",
    "replying_to_status": "100",
    "media": {"photos": [{"type": "photo", "url": PHOTO, "width": 1398, "height": 2034}]},
}
PARENT = {"text": "Model zrobił cały film promocyjny za jednym razem", "author": AUTHOR, "replying_to": None}


def x_client(responses: dict[str, httpx.Response]) -> httpx.Client:
    """Answers by host + path, so the post and its parent on the same API can differ."""

    def handler(request: httpx.Request) -> httpx.Response:
        return responses.get(f"{request.url.host}{request.url.path}", httpx.Response(404))

    return httpx.Client(transport=httpx.MockTransport(handler))


def fx(tweet: dict) -> httpx.Response:
    return httpx.Response(200, json={"code": 200, "tweet": tweet})


def test_post_ze_zdjeciem_zwraca_adres_zdjecia_i_watek_autora() -> None:
    client = x_client({
        "api.fxtwitter.com/i/status/200": fx(REPLY),
        "api.fxtwitter.com/jan_kowalski/status/100": fx(PARENT),
    })

    page = fetch.fetch("https://x.com/i/status/200", client=client)

    # the earlier post of the author's thread comes first, then the post itself
    assert page.text == "Model zrobił cały film promocyjny za jednym razem\n\na tutaj prompt"
    assert page.image_urls == ["https://pbs.twimg.com/media/AbCdEf123.jpg?name=large"]
    assert page.author == "Jan Kowalski (@jan_kowalski)"


def test_odpowiedz_komus_innemu_nie_dociaga_cudzego_posta() -> None:
    reply = {**REPLY, "replying_to": "ktos_inny", "media": None}
    client = x_client({"api.fxtwitter.com/jan_kowalski/status/200": fx(reply)})
    page = fetch.fetch("https://x.com/jan_kowalski/status/200", client=client)
    assert page.text == "a tutaj prompt"
    assert page.image_urls == []


def test_rodzic_ktory_nie_dziala_nie_psuje_posta() -> None:
    client = x_client({"api.fxtwitter.com/jan_kowalski/status/200": fx(REPLY)})
    page = fetch.fetch("https://x.com/jan_kowalski/status/200", client=client)
    assert page.text == "a tutaj prompt"


def test_cytowany_post_jest_w_tresci() -> None:
    tweet = {
        "text": "Dokładnie to",
        "author": AUTHOR,
        "quote": {"text": "Długi cytowany wątek o SQL", "author": {"screen_name": "ktos"},
                  "media": {"photos": [{"url": "https://pbs.twimg.com/media/Q.png?name=orig"}]}},
    }
    client = x_client({"api.fxtwitter.com/jan_kowalski/status/300": fx(tweet)})
    page = fetch.fetch("https://twitter.com/jan_kowalski/status/300?s=12", client=client)
    assert "Dokładnie to" in page.text
    assert "--- Quoted post by @ktos ---\nDługi cytowany wątek o SQL" in page.text
    assert page.image_urls == ["https://pbs.twimg.com/media/Q.png?name=large"]


def test_vxtwitter_gdy_fxtwitter_nie_dziala() -> None:
    vx = {
        "text": "20 szablonów otwarć postów, uzupełnij nawiasy",
        "user_name": "Ktoś",
        "user_screen_name": "ktos",
        "media_extended": [{"type": "image", "url": "https://pbs.twimg.com/media/V.jpg"}, {"type": "video", "url": "https://v/x.mp4"}],
    }
    client = x_client({
        "api.fxtwitter.com/ktos/status/400": httpx.Response(500),
        "api.vxtwitter.com/Twitter/status/400": httpx.Response(200, json=vx),
    })
    page = fetch.fetch("https://x.com/ktos/status/400", client=client)
    assert page.text.startswith("20 szablonów")
    assert page.author == "Ktoś (@ktos)"
    assert page.image_urls == ["https://pbs.twimg.com/media/V.jpg?name=large"]


@pytest.mark.parametrize(
    "url",
    ["https://x.com/i/web/status/500", "https://fxtwitter.com/ktos/status/500", "https://vxtwitter.com/ktos/status/500"],
)
def test_inne_formy_adresu_posta(url: str) -> None:
    tweet = {"text": "Treść posta", "author": AUTHOR}
    client = x_client({
        "api.fxtwitter.com/i/status/500": fx(tweet),  # fxtwitter has no /i/web/ path
        "api.fxtwitter.com/ktos/status/500": fx(tweet),
    })
    assert fetch.fetch(url, client=client).text == "Treść posta"


def test_oembed_dostaje_adres_x_a_nie_lustra() -> None:
    """oEmbed answers 404 for fxtwitter.com/... addresses: it is sent twitter.com/<user>/status/<id>."""
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "publish.twitter.com":
            asked.append(request.url.params["url"])
            return httpx.Response(200, json={"author_name": "K", "html": "<blockquote><p>Treść z oEmbed</p></blockquote>"})
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    assert fetch.fetch("https://fxtwitter.com/ktos/status/700/photo/1", client=client).text == "Treść z oEmbed"
    assert asked == ["https://twitter.com/ktos/status/700"]


def test_zdjecia_posta_przed_zdjeciami_watku() -> None:
    """Processing reads only the first X_POST_IMAGES photos: the saved post's own go first."""
    parent = {**PARENT, "media": {"photos": [{"url": "https://pbs.twimg.com/media/P.jpg"}]}}
    client = x_client({
        "api.fxtwitter.com/i/status/200": fx(REPLY),
        "api.fxtwitter.com/jan_kowalski/status/100": fx(parent),
    })
    page = fetch.fetch("https://x.com/i/status/200", client=client)
    assert page.image_urls == [
        "https://pbs.twimg.com/media/AbCdEf123.jpg?name=large",
        "https://pbs.twimg.com/media/P.jpg?name=large",
    ]


def test_post_z_samym_zdjeciem_nie_jest_bledem_przy_pobieraniu() -> None:
    tweet = {"text": "https://t.co/abc", "author": AUTHOR, "media": {"photos": [{"url": PHOTO}]}}
    client = x_client({"api.fxtwitter.com/jan_kowalski/status/600": fx(tweet)})
    page = fetch.fetch("https://x.com/jan_kowalski/status/600", client=client)
    assert page.image_urls  # the content comes from the photo in processing


def test_pobranie_obrazka() -> None:
    client = x_client({"pbs.twimg.com/media/A.jpg": httpx.Response(200, content=b"JPEG", headers={"content-type": "image/jpeg"})})
    assert fetch.download_image("https://pbs.twimg.com/media/A.jpg?name=large", client=client) == b"JPEG"

    html = x_client({"pbs.twimg.com/media/A.jpg": httpx.Response(200, text="<html>", headers={"content-type": "text/html"})})
    with pytest.raises(fetch.FetchError):
        fetch.download_image("https://pbs.twimg.com/media/A.jpg", client=html)


# --- processing: the text from the photos goes into the save ---------------------------------


def png_bytes(tmp_path: Path) -> bytes:
    path = tmp_path / "photo.png"
    Image.new("RGB", (800, 600), "white").save(path)
    return path.read_bytes()


def describe_page(url: str, text: str, title: str | None, author: str | None) -> LinkAnalysis:
    return LinkAnalysis(title="Prompt", summary="Prompt z obrazka.", kind="pomysł", tags=["ai"], source_app="X")


def embed(text: str) -> list[float]:
    return [0.1] * 384


def read_photo(image_bytes: bytes, media_type: str) -> SaveAnalysis:
    assert media_type == "image/webp" and image_bytes[:4] == b"RIFF"
    return SaveAnalysis(title="t", summary="s", kind="inne", tags=[], source_app=None, url=None,
                        content_text="Create a 30-second promo video for...")


def insert_link(conn: psycopg.Connection, url: str) -> object:
    save_id = uuid4()
    saves.insert_capture(conn, save_id, source_type="link", url=url)
    return save_id


def test_tekst_ze_zdjecia_trafia_do_zapisu(db_conn: psycopg.Connection, images_dir: Path, tmp_path: Path) -> None:
    save_id = insert_link(db_conn, "https://x.com/i/status/200")
    photo = png_bytes(tmp_path)
    downloaded: list[str] = []

    def fake_fetch(url: str) -> fetch.FetchedPage:
        return fetch.FetchedPage(text="a tutaj prompt", author="Jan Kowalski (@jan_kowalski)", image_urls=[PHOTO])

    def download(url: str) -> bytes:
        downloaded.append(url)
        return photo

    processing.process_save(save_id, analyze=read_photo, analyze_page=describe_page, fetch_page=fake_fetch,
                            embed=embed, download_image=download)

    row = db_conn.execute("SELECT content_text, error, processed_at IS NOT NULL FROM saves WHERE id = %s", (save_id,)).fetchone()
    assert row == ("a tutaj prompt\n\n[Image 1]\nCreate a 30-second promo video for...", None, True)
    assert downloaded == [PHOTO]


def test_zdjecie_ktore_nie_dziala_zostawia_sam_tekst(db_conn: psycopg.Connection, images_dir: Path) -> None:
    save_id = insert_link(db_conn, "https://x.com/i/status/200")

    def fake_fetch(url: str) -> fetch.FetchedPage:
        return fetch.FetchedPage(text="a tutaj prompt", image_urls=[PHOTO])

    def download(url: str) -> bytes:
        raise fetch.FetchError("HTTP 403")

    processing.process_save(save_id, analyze=read_photo, analyze_page=describe_page, fetch_page=fake_fetch,
                            embed=embed, download_image=download)

    row = db_conn.execute("SELECT content_text, error FROM saves WHERE id = %s", (save_id,)).fetchone()
    assert row == ("a tutaj prompt", None)


def test_limit_zdjec_i_wylaczenie(
    db_conn: psycopg.Connection, images_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    photo = png_bytes(tmp_path)
    downloaded: list[str] = []

    def fake_fetch(url: str) -> fetch.FetchedPage:
        return fetch.FetchedPage(text="post", image_urls=[f"https://pbs.twimg.com/media/{n}.jpg" for n in range(6)])

    def download(url: str) -> bytes:
        downloaded.append(url)
        return photo

    monkeypatch.setattr(settings, "x_post_images", 2)
    processing.process_save(insert_link(db_conn, "https://x.com/a/status/1"), analyze=read_photo,
                            analyze_page=describe_page, fetch_page=fake_fetch, embed=embed, download_image=download)
    assert len(downloaded) == 2

    monkeypatch.setattr(settings, "x_post_images", 0)
    processing.process_save(insert_link(db_conn, "https://x.com/a/status/2"), analyze=read_photo,
                            analyze_page=describe_page, fetch_page=fake_fetch, embed=embed, download_image=download)
    assert len(downloaded) == 2


def test_samo_zdjecie_bez_tekstu_to_blad(db_conn: psycopg.Connection, images_dir: Path) -> None:
    save_id = insert_link(db_conn, "https://x.com/a/status/3")

    def fake_fetch(url: str) -> fetch.FetchedPage:
        return fetch.FetchedPage(text="https://t.co/abc", image_urls=[PHOTO])

    def download(url: str) -> bytes:
        raise fetch.FetchError("HTTP 404")

    processing.process_save(save_id, analyze=read_photo, analyze_page=describe_page, fetch_page=fake_fetch,
                            embed=embed, download_image=download)

    row = db_conn.execute("SELECT processed_at, error FROM saves WHERE id = %s", (save_id,)).fetchone()
    assert row is not None and row[0] is None and row[1].startswith("FetchError: fetched only a link")


def test_zrzut_posta_ze_zdjeciem_zostawia_tekst_ze_zrzutu(db_conn: psycopg.Connection, images_dir: Path) -> None:
    """A screenshot already shows the photo; the fetched text (a bare link, or a caption) must not
    replace what the vision model read from the screenshot."""
    for fetched_text, expected_page_text in (("https://t.co/abc", None), ("a tutaj prompt", "a tutaj prompt")):
        save_id = uuid4()
        original = images_dir / "incoming" / f"{save_id}.png"
        original.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (400, 800), "white").save(original)
        saves.insert_capture(db_conn, save_id, source_type="screenshot", image_path=str(original),
                             url="https://x.com/jan_kowalski/status/900")

        def fake_fetch(url: str, text: str = fetched_text) -> fetch.FetchedPage:
            return fetch.FetchedPage(text=text, image_urls=[PHOTO])

        processing.process_save(save_id, analyze=read_photo, analyze_page=describe_page,
                                fetch_page=fake_fetch, embed=embed)

        row = db_conn.execute("SELECT content_text, page_text, error FROM saves WHERE id = %s", (save_id,)).fetchone()
        assert row == ("Create a 30-second promo video for...", expected_page_text, None)
