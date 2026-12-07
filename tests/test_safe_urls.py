"""The SSRF check: which addresses the server may fetch (app/safe_urls.py), and that app/fetch.py
applies it to the first address and to every redirect."""

import httpx
import pytest

from app import fetch, safe_urls
from app.config import settings

# The real resolver, kept before the autouse fixture in conftest.py replaces it for each test.
REAL_RESOLVE = safe_urls.resolve


def fixed(*addresses: str) -> safe_urls.Resolver:
    return lambda host: list(addresses)


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.5", "172.18.0.2", "192.168.1.10", "169.254.169.254", "0.0.0.0", "::1",
     "fe80::1", "fd00::1", "::ffff:127.0.0.1", "100.64.0.1"],
)
def test_private_and_local_addresses_are_blocked(address: str) -> None:
    with pytest.raises(safe_urls.BlockedAddress):
        safe_urls.check("http://somewhere.example/page", resolver=fixed(address))


def test_public_address_passes() -> None:
    safe_urls.check("https://example.com/a", resolver=fixed("93.184.216.34", "2606:2800:220:1::1"))


def test_one_private_address_among_public_ones_blocks() -> None:
    with pytest.raises(safe_urls.BlockedAddress):
        safe_urls.check("https://example.com/", resolver=fixed("93.184.216.34", "10.0.0.1"))


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://example.com/x", "gopher://x", "http:///nohost"])
def test_other_schemes_and_missing_host_are_blocked(url: str) -> None:
    with pytest.raises(safe_urls.BlockedAddress):
        safe_urls.check(url, resolver=fixed("93.184.216.34"))


def test_ip_literal_in_url_is_resolved_and_blocked() -> None:
    # The real resolver: getaddrinfo returns an IP literal as it is, without any DNS query.
    with pytest.raises(safe_urls.BlockedAddress):
        safe_urls.check("http://127.0.0.1:5432/", resolver=REAL_RESOLVE)


def test_setting_allows_private_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "fetch_private_addresses", True)
    safe_urls.check("http://192.168.1.10/wiki", resolver=fixed("192.168.1.10"))
    with pytest.raises(safe_urls.BlockedAddress):  # the scheme is still checked
        safe_urls.check("file:///etc/passwd", resolver=fixed("127.0.0.1"))


def _resolve_by_host(monkeypatch: pytest.MonkeyPatch, table: dict[str, str]) -> None:
    monkeypatch.setattr(safe_urls, "resolve", lambda host: [table[host]])


def test_redirect_to_internal_address_is_not_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    _resolve_by_host(monkeypatch, {"public.example": "93.184.216.34", "metadata.internal": "169.254.169.254"})
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://metadata.internal/latest/"})

    client = httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True)
    with pytest.raises(fetch.FetchError, match="private or local"):
        fetch._get(client, "https://public.example/article")
    assert requested == ["https://public.example/article"]


def test_relative_redirect_is_followed(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old":
            return httpx.Response(301, headers={"location": "/new"})
        return httpx.Response(200, text="ok")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    response = fetch._get(client, "https://example.com/old")
    assert response.status_code == 200
    assert str(response.url) == "https://example.com/new"


def test_redirect_loop_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "https://example.com/loop"})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(fetch.FetchError, match="redirects"):
        fetch._get(client, "https://example.com/start")


def test_feed_download_is_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    from app import feeds

    _resolve_by_host(monkeypatch, {"router.local": "192.168.0.1"})
    with pytest.raises(feeds.FeedError, match="private or local"):
        feeds.download("http://router.local/rss")
