"""Fetching the content behind a link: an article from a web page or a full post from X.

- Regular pages: we download the HTML and extract only the article text with the `trafilatura`
  library (it skips menus, footers and ads) as Markdown, so subheadings, lists and tables survive.
  Compared with Defuddle (pydefuddle 0.1.0) and readability on 16 pages on 24.11.2026: trafilatura
  returned as much content or more, and the differences in Defuddle's favour were mostly menus
  and footers (docs/dev/13-tresc-stron.md).
- Posts on X: X shows no content without logging in, so we use the public fxtwitter API
  (full text, including long posts and X articles). When it fails, the vxtwitter API, and when that
  fails too, X's official oEmbed gives the post text.
  A post is often just a caption ("here is the prompt", "20 templates, fill the brackets") and the
  real content is in an attached image, or the post is the next part of its author's own thread.
  So we also return the addresses of the attached photos (processing reads their text with the vision
  model, app/processing.py), add the earlier posts of the author's thread above the post, and add the
  quoted post below it.
- When nothing but a link is left after fetching (e.g. a post that only points to an X article),
  we raise FetchError: an error that can be retried is better than a save described as
  "content unavailable".
Note: the address of an X post is sent to these external services (owner's decision, 19.11.2026).
"""

import html
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import httpx
import trafilatura

from app import __version__, safe_urls
from app.config import settings

# The most we read from a single page. An article is usually a few hundred KB of HTML.
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT_SECONDS = 20
# The most redirects followed for one fetch (httpx's own default is 20).
MAX_REDIRECTS = 10
# Version shown in the User-Agent header (app/__init__.py).
VERSION = __version__
# The most earlier posts of the author's own thread added above a post.
MAX_THREAD_PARENTS = 3


def user_agent(public_url: str) -> str:
    """User-Agent for outgoing requests. With PUBLIC_URL set, it points site owners to this server
    (the usual "+URL" convention for bots); without it, there is no link at all."""
    base = f"Mozilla/5.0 (compatible; Chilli/{VERSION}"
    url = public_url.strip().rstrip("/")
    return f"{base}; +{url})" if url else f"{base})"


# Computed once at import; app/feeds.py uses it as well.
USER_AGENT = user_agent(settings.public_url)

# A post address: x.com, twitter.com or a mirror people share instead (fxtwitter.com, vxtwitter.com,
# fixupx.com, fixvx.com), then /user/status/number, /i/status/number or /i/web/status/number.
X_HOST = re.compile(r"^https?://(?:www\.|mobile\.)?(?:x|twitter|fxtwitter|vxtwitter|fixupx|fixvx)\.com/")
X_STATUS = re.compile(
    r"^https?://(?:www\.|mobile\.)?(?:x|twitter|fxtwitter|vxtwitter|fixupx|fixvx)\.com/"
    r"(i/web|\w+)/status(?:es)?/(\d+)"
)
# The backslash trafilatura puts in Markdown before _, *, [, ] and # (ROW\_NUMBER). We remove it
# so names from code and SQL can be found by search and read normally. The character class is
# deliberately narrow, and code fragments (`...` and ```...```) are left alone: there a backslash
# can be part of the content (\d+\.).
MARKDOWN_ESCAPE = re.compile(r"\\([_*\[\]#])")
CODE_SPAN = re.compile(r"(```.*?```|`[^`\n]*`)", re.S)
# A URL, cut out of the text when checking whether anything besides links is left.
ANY_URL = re.compile(r"https?://\S+")


@dataclass
class FetchedPage:
    """Result of a fetch: the text to save and, if available, the title or author."""

    text: str
    title: str | None = None
    author: str | None = None
    # True when instead of the article we only have more loosely extracted text or the meta
    # description. A screenshot with such a URL then keeps its own text (usually more complete).
    partial: bool = False
    # Photos attached to an X post (and its thread and quoted post). Processing reads their text with
    # the vision model and adds it to `text`. field(default_factory=list): every page gets its own list.
    image_urls: list[str] = field(default_factory=list)


class FetchError(Exception):
    """Could not fetch the content behind a link."""


def fetch(url: str, client: httpx.Client | None = None) -> FetchedPage:
    """Fetches the content behind `url`. `client` can be replaced in tests."""
    own_client = client is None
    if client is None:
        client = httpx.Client(
            timeout=TIMEOUT_SECONDS, follow_redirects=True, headers={"User-Agent": USER_AGENT}
        )
    try:
        match = X_STATUS.match(url)
        if match:
            # fxtwitter knows /i/status/<id> but not /i/web/status/<id> (checked live, 12.2026).
            user = "i" if match.group(1) == "i/web" else match.group(1)
            page = _fetch_x_post(client, user=user, status_id=match.group(2))
        else:
            page = _fetch_article(client, url)
    finally:
        if own_client:
            client.close()
    # A post with only a photo has no text yet: its content comes from the photo in processing,
    # which raises the same error when the photo has no text either.
    if is_only_links(page.text) and not page.image_urls:
        raise FetchError(f"fetched only a link, no content: {url}")
    return page


def download_image(url: str, client: httpx.Client | None = None) -> bytes:
    """Downloads one image (a photo attached to an X post). The same address checks and size limit
    as a page. `client` can be replaced in tests."""
    own_client = client is None
    if client is None:
        client = httpx.Client(timeout=TIMEOUT_SECONDS, headers={"User-Agent": USER_AGENT})
    try:
        response = _get(client, url)
    finally:
        if own_client:
            client.close()
    if not response.headers.get("content-type", "").startswith("image/"):
        raise FetchError(f"not an image: {url}")
    return response.content


def is_only_links(text: str | None) -> bool:
    """Whether the text holds nothing but URLs and whitespace (empty text counts too).
    Length is deliberately not checked: a short post is still valid content."""
    return not ANY_URL.sub("", text or "").strip()


def _get(client: httpx.Client, url: str) -> httpx.Response:
    """GET with redirects followed here, one hop at a time, so that every address on the way is
    checked by safe_urls before it is requested (httpx's own redirect following would skip that)."""
    for _ in range(MAX_REDIRECTS + 1):
        try:
            safe_urls.check(url)
        except safe_urls.BlockedAddress as error:
            raise FetchError(str(error)) from error
        try:
            # stream: only the status and headers arrive here; _read_limited then reads the body.
            with client.stream("GET", url, follow_redirects=False) as streamed:
                response = _read_limited(streamed, url)
        except httpx.HTTPError as error:
            raise FetchError(f"{type(error).__name__}: {url}") from error
        location = response.headers.get("location")
        if not response.is_redirect or not location:
            break
        # Location may be relative ("/new-path"): resolve it against the address just requested.
        url = str(response.url.join(location))
    else:
        raise FetchError(f"more than {MAX_REDIRECTS} redirects: {url}")
    if response.status_code != 200:
        raise FetchError(f"HTTP {response.status_code}: {url}")
    return response


def _read_limited(streamed: httpx.Response, url: str) -> httpx.Response:
    """The response with its body, read piece by piece and given up as soon as it passes MAX_BYTES.
    Without this a link to a film or a disk image would first be loaded into memory whole.
    The body of a redirect or an error is not read at all: nobody uses it."""
    body = bytearray()
    if streamed.status_code == 200:
        for chunk in streamed.iter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                raise FetchError(f"page larger than {MAX_BYTES // 1024 // 1024} MB: {url}")
    # iter_bytes has already decompressed the body, so the copy must not say it is still compressed.
    headers = [(k, v) for k, v in streamed.headers.multi_items() if k not in ("content-encoding", "content-length", "transfer-encoding")]
    return httpx.Response(streamed.status_code, headers=headers, content=bytes(body), request=streamed.request)


def _extract(html_text: str, favor_recall: bool = False) -> str | None:
    """Article text as Markdown, without backslashes before punctuation."""
    text = trafilatura.extract(
        html_text, include_comments=False, favor_recall=favor_recall, output_format="markdown"
    )
    if not text:
        return text
    # split with a group in the pattern returns, alternately: text, code, text, code...
    # (code at odd positions)
    parts = CODE_SPAN.split(text)
    return "".join(part if i % 2 else MARKDOWN_ESCAPE.sub(r"\1", part) for i, part in enumerate(parts))


def _fetch_article(client: httpx.Client, url: str) -> FetchedPage:
    response = _get(client, url)
    text = _extract(response.text)
    metadata = trafilatura.extract_metadata(response.text)
    partial = False
    # X pages (other than a post) show only a generic site description without logging in: we skip
    # the looser attempts there, because they would produce a save with that description instead of an error.
    if is_only_links(text) and not X_HOST.match(url):
        # Second, looser attempt: favor_recall takes more text, sometimes at the cost of junk.
        text = _extract(response.text, favor_recall=True)
        if is_only_links(text) and metadata and metadata.description:
            # Last resort: the page description from meta (og:description). Little, but better than nothing.
            text = metadata.description
        partial = True
    if is_only_links(text):
        raise FetchError(f"no article text found: {url}")
    return FetchedPage(
        text=text,
        title=metadata.title if metadata else None,
        author=metadata.author if metadata else None,
        partial=partial,
    )


def _fetch_x_post(client: httpx.Client, user: str, status_id: str) -> FetchedPage:
    """The post through fxtwitter, then vxtwitter, then X's oEmbed: the first that answers wins."""
    try:
        return _from_fxtwitter(client, user, status_id)
    except (FetchError, ValueError, KeyError, TypeError, AttributeError):
        pass  # the external service failed, below we try the next one
    try:
        return _from_vxtwitter(client, status_id)
    except (FetchError, ValueError, KeyError, TypeError, AttributeError):
        pass
    # oEmbed accepts only X's own address form, not a mirror (fxtwitter.com/... answers 404).
    return _from_oembed(client, f"https://twitter.com/{user}/status/{status_id}")


def _fx_tweet(client: httpx.Client, user: str, status_id: str) -> dict:
    """The post as fxtwitter returns it (the "tweet" object)."""
    return _get(client, f"https://api.fxtwitter.com/{user}/status/{status_id}").json()["tweet"]


def _from_fxtwitter(client: httpx.Client, user: str, status_id: str) -> FetchedPage:
    tweet = _fx_tweet(client, user, status_id)
    author = tweet["author"]
    author_label = f'{author["name"]} (@{author["screen_name"]})'
    article = _x_article(tweet.get("article"))
    if article is not None:
        return _with_x_article(FetchedPage(text=tweet["text"], author=author_label), article)

    parents = _thread_parents(client, tweet)
    parts = [p["text"] for p in parents if p.get("text")] + [tweet["text"]]
    # The saved post's own photos first: processing reads only the first X_POST_IMAGES.
    image_urls = _fx_photos(tweet)
    quote = tweet.get("quote")
    if isinstance(quote, dict) and quote.get("text"):
        quoted_by = (quote.get("author") or {}).get("screen_name", "?")
        parts.append(f"--- Quoted post by @{quoted_by} ---\n{quote['text']}")
        image_urls += _fx_photos(quote)
    image_urls += [u for p in parents for u in _fx_photos(p)]
    post = FetchedPage(text="\n\n".join(parts), author=author_label, image_urls=image_urls)
    return _with_linked_article(client, post, _external_links(tweet))


def _thread_parents(client: httpx.Client, tweet: dict) -> list[dict]:
    """Earlier posts of the author's own thread, oldest first (at most MAX_THREAD_PARENTS).
    A reply to someone else is not followed: that is another person's post, not this one's content.
    A parent that fails to load ends the walk; what was loaded so far stays."""
    parents: list[dict] = []
    author = (tweet.get("author") or {}).get("screen_name", "").lower()
    current = tweet
    while len(parents) < MAX_THREAD_PARENTS:
        parent_id = current.get("replying_to_status")
        if not parent_id or (current.get("replying_to") or "").lower() != author:
            break
        try:
            current = _fx_tweet(client, author, str(parent_id))
        except (FetchError, ValueError, KeyError, TypeError):
            break
        parents.insert(0, current)
    return parents


def _fx_photos(tweet: dict) -> list[str]:
    """Addresses of the photos attached to a post in the fxtwitter response."""
    photos = ((tweet.get("media") or {}).get("photos")) or []
    return [_photo_size(p["url"]) for p in photos if isinstance(p, dict) and p.get("url")]


def _photo_size(url: str) -> str:
    """X serves photos in sizes chosen by ?name=. "orig" can be several MB; "large" (up to 2048 px)
    is enough to read text and more than the vision model gets anyway (IMAGE_MAX_SIDE)."""
    parts = urlsplit(url)
    if parts.hostname != "pbs.twimg.com":
        return url
    return f"{parts.scheme}://{parts.netloc}{parts.path}?name=large"


def _from_vxtwitter(client: httpx.Client, status_id: str) -> FetchedPage:
    """The second public API with the same data (different field names)."""
    data = _get(client, f"https://api.vxtwitter.com/Twitter/status/{status_id}").json()
    parts = [data["text"]]
    images = [m["url"] for m in data.get("media_extended") or [] if m.get("type") == "image"]
    quote = data.get("qrt")
    if isinstance(quote, dict) and quote.get("text"):
        parts.append(f"--- Quoted post by @{quote.get('user_screen_name', '?')} ---\n{quote['text']}")
        images += [m["url"] for m in quote.get("media_extended") or [] if m.get("type") == "image"]
    return FetchedPage(
        text="\n\n".join(parts),
        author=f'{data["user_name"]} (@{data["user_screen_name"]})',
        image_urls=[_photo_size(u) for u in images],
    )


def _from_oembed(client: httpx.Client, url: str) -> FetchedPage:
    """X's official oEmbed: only the post text, no photos. The last resort."""
    # httpx.URL with params encodes the post address in the query string itself (?, & etc.).
    oembed_url = httpx.URL("https://publish.twitter.com/oembed", params={"omit_script": 1, "url": url})
    data = _get(client, str(oembed_url)).json()
    # oEmbed returns HTML: the post text is in <p>…</p>, lines separated by <br>.
    paragraph = re.search(r"<p[^>]*>(.*?)</p>", data.get("html", ""), re.S)
    if not paragraph:
        raise FetchError(f"no post content: {url}")
    text = re.sub(r"<br\s*/?>", "\n", paragraph.group(1))
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return FetchedPage(text=text, author=data.get("author_name"))


def _external_links(tweet: dict) -> list[str]:
    """Expanded links from the post (fxtwitter gives them in raw_text.facets), without links to X itself."""
    facets = (tweet.get("raw_text") or {}).get("facets") or []
    links = [f.get("replacement", "") for f in facets if f.get("type") == "url"]
    return [link for link in links if link.startswith("http") and not X_HOST.match(link)]


def _with_linked_article(client: httpx.Client, post: FetchedPage, links: list[str]) -> FetchedPage:
    """A post linking to an article: we append the content of the first linked page below the post.
    When the page fails, the post alone remains (that is still a valid save)."""
    if not links:
        return post
    try:
        article = _fetch_article(client, links[0])
    except FetchError:
        return post
    return FetchedPage(
        text=f"{post.text}\n\n--- Content of the linked page ({links[0]}) ---\n{article.text}",
        title=article.title,
        author=post.author,
        image_urls=post.image_urls,
    )


def _x_article(article: dict | None) -> FetchedPage | None:
    """An X article (long text written on X) from the fxtwitter response: title and content blocks.

    The blocks use the Draft.js editor format: each has a `type` and `text`. Headings are marked
    with `##`, list items with `-`, and an `atomic` block (image, chart) is replaced with its caption
    from `entityMap`. Unknown block types are saved as a plain paragraph, so nothing gets lost.
    """
    if not article:
        return None
    content = article.get("content") or {}
    # entityMap comes as a list of {key: "0", value: {...}}; the keys are strings, but in blocks
    # (entityRanges) they are numbers, so everything is converted to strings for comparison.
    entities = {str(e.get("key")): e.get("value") or {} for e in content.get("entityMap") or []}
    lines: list[str] = []
    for block in content.get("blocks") or []:
        kind = block.get("type", "")
        text = (block.get("text") or "").strip()
        if kind == "atomic":
            for entity_range in block.get("entityRanges") or []:
                caption = ((entities.get(str(entity_range.get("key"))) or {}).get("data") or {}).get("caption")
                if caption:
                    lines.append(f"[Image: {caption}]")
        elif not text:
            continue
        elif kind.startswith("header"):
            lines.append(f"## {text}")
        elif kind == "unordered-list-item":
            lines.append(f"- {text}")
        elif kind == "ordered-list-item":
            lines.append(f"1. {text}")
        elif kind == "blockquote":
            lines.append(f"> {text}")
        else:
            lines.append(text)
    body = "\n\n".join(lines) or (article.get("preview_text") or "")
    if is_only_links(body):
        return None
    title = article.get("title")
    return FetchedPage(text=f"{title}\n\n{body}" if title else body, title=title)


def _with_x_article(post: FetchedPage, article: FetchedPage) -> FetchedPage:
    """A post pointing to an X article: the article content, with the author's comment above it
    if they wrote anything besides the link."""
    text = article.text if is_only_links(post.text) else f"{post.text}\n\n{article.text}"
    return FetchedPage(text=text, title=article.title, author=post.author)
