"""The key that tells whether two saved links point to the same thing (stored in saves.url_key).

Saving a link that is already in Chilli must not create a second save (app/saves.py insert_link).
Addresses of the same page differ in details that do not change the content, so we compare a
normalised form instead of the raw address:

    https://www.Example.com/post/?utm_source=x#comments  ->  example.com/post
    http://example.com/post                              ->  example.com/post
    https://x.com/someone/status/123?s=12&t=abc          ->  x.com/status/123
    https://twitter.com/i/web/status/123                 ->  x.com/status/123
    https://example-app.com/                             ->  example-app.com

Rules:
- http and https are the same, "www." and "mobile." are dropped, the host is lowercase.
- A trailing "/" and the "#..." part are dropped. The path keeps its letter case (servers may treat
  /Post and /post as different pages).
- Tracking parameters are dropped (utm_*, fbclid, gclid...). Short ones like ?s= or ?t= are dropped
  only on X: elsewhere they can be part of the address (YouTube ?t= is the start time).
- A post on X is keyed by its number alone: the same post is shared as /i/status/N, /user/status/N,
  twitter.com/..., fxtwitter.com/... and with ?s=12&t=... from the app.
- A bare domain is a valid key here (unlike app/dedupe.py normalize_url for screenshots): a link
  shared on purpose to a home page is that page.
"""

import re
from urllib.parse import parse_qsl, urlencode, urlsplit

# Parameters added by ad platforms, newsletters and share buttons. Removing them never changes the page.
TRACKING_PARAMS = {
    "fbclid", "gclid", "dclid", "gbraid", "wbraid", "msclkid", "yclid", "twclid", "igshid", "igsh",
    "mc_cid", "mc_eid", "ref_src", "ref_url", "si", "rcm", "feature", "_hsenc", "_hsmi", "mkt_tok",
}
# Hosts that show X posts: X itself and the mirror sites people share instead of it.
X_HOSTS = {"x.com", "twitter.com", "fxtwitter.com", "vxtwitter.com", "fixupx.com", "fixvx.com", "nitter.net"}
# /user/status/N, /i/status/N, /i/web/status/N, also with /photo/1 or /video/1 after the number.
X_STATUS_PATH = re.compile(r"^/(?:\w+|i/web|i)/status(?:es)?/(\d+)")


def link_key(url: str | None) -> str | None:
    """The normalised form of `url`, or None when it is not an http(s) address."""
    if not url or not url.strip():
        return None
    url = url.strip()
    parts = urlsplit(url if "://" in url else f"https://{url}")
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return None
    host = parts.hostname.lower().removeprefix("www.").removeprefix("mobile.")
    if parts.port and parts.port not in (80, 443):
        host = f"{host}:{parts.port}"

    if host in X_HOSTS:
        match = X_STATUS_PATH.match(parts.path)
        if match:
            return f"x.com/status/{match.group(1)}"

    path = parts.path.rstrip("/")
    on_x = host in X_HOSTS
    params = sorted(
        (key, value) for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not _is_tracking(key.lower(), on_x)
    )
    query = f"?{urlencode(params)}" if params else ""
    return f"{host}{path}{query}"


def _is_tracking(key: str, on_x: bool) -> bool:
    if key.startswith("utm_") or key in TRACKING_PARAMS:
        return True
    # The X app adds ?s=12&t=... (and sometimes ?a=..., ?ref=...) when sharing.
    return on_x and key in {"s", "t", "a", "ref"}
