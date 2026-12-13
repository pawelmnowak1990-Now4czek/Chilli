"""0.3.0: the key that decides whether two links are the same save (app/link_key.py)."""

import pytest

from app.link_key import link_key


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        # a bare domain is a valid key, with or without www, slash, http
        ("https://aplikacja-przyklad.pl/", "aplikacja-przyklad.pl"),
        ("http://www.aplikacja-przyklad.pl", "aplikacja-przyklad.pl"),
        ("https://APLIKACJA-PRZYKLAD.pl:443/", "aplikacja-przyklad.pl"),
        # tracking parameters and the fragment go, real parameters stay (sorted)
        ("https://a.pl/artykul/?utm_source=x&utm_medium=y#komentarze", "a.pl/artykul"),
        ("https://a.pl/artykul?fbclid=abc&id=7", "a.pl/artykul?id=7"),
        ("https://a.pl/szukaj?b=2&a=1", "a.pl/szukaj?a=1&b=2"),
        ("https://m.youtube.com/watch?v=abc&si=xyz", "m.youtube.com/watch?v=abc"),
        # s, t, ref are dropped only on X: elsewhere they may be the content
        ("https://a.pl/strona?s=12", "a.pl/strona?s=12"),
        # X posts: one key per status id, whatever the address form
        ("https://x.com/autor_postu/status/1800000000000000001?s=46&t=abc", "x.com/status/1800000000000000001"),
        ("https://twitter.com/i/web/status/1800000000000000001", "x.com/status/1800000000000000001"),
        ("https://mobile.twitter.com/i/status/1800000000000000001/", "x.com/status/1800000000000000001"),
        ("https://fxtwitter.com/a/status/1800000000000000001/photo/1", "x.com/status/1800000000000000001"),
        # not a link
        ("ftp://a.pl/plik", None),
        ("", None),
        (None, None),
    ],
)
def test_link_key(url: str | None, expected: str | None) -> None:
    assert link_key(url) == expected


def test_rozne_strony_rozne_klucze() -> None:
    assert link_key("https://a.pl/jeden") != link_key("https://a.pl/dwa")
    assert link_key("https://x.com/a/status/1") != link_key("https://x.com/a/status/2")
