# The full text of X articles, and links without content

The problem (21.11.2026): a link to an X article (long text written on X, where the post address points to
`x.com/i/article/…`) was saved as the address alone, and Claude described it as "content unavailable".
The cause: fxtwitter returns the whole article in the field `tweet.article` (the title and blocks of content), and
`app/fetch.py` read only `tweet.text`, which for an article holds just the link.
The fetch worked; reading the answer was the problem.

What was built:

- `app/fetch.py`:
  - an X article: the title and the blocks (the Draft.js editor format) turned into text; headings as `## `, list items
    as `- `, images as `[Image: caption]`, unknown block types as a plain paragraph.
    When the author wrote something besides the link, that comment stays above the article.
  - when only a link or nothing is left after the fetch, a `FetchError` instead of a save without content.
    The save then has the error in the `error` column and can be retried. The length is not checked,
    because a short post is valid content.
  - regular pages: when `trafilatura` finds nothing, a second, looser attempt (`favor_recall`), and at the end the page
    description from meta (`og:description`). Such a result has `partial=True`: a screenshot with this address then
    keeps its own text, because one sentence of description must not overwrite a full reading of the screen. For X
    pages other than a post there are no looser attempts (without logging in X shows only a general description of the
    service).
- `app/reprocess.py`: processing links without content and links with an error again.
  The status and the note stay.

On the server, after the deployment:

```
cd /opt/chilli
docker compose exec api python -m app.reprocess
docker compose exec api python -m app.reprocess --apply
```

The first command only shows the candidates, the second processes them again (a paid Claude call per save).

Not done: links embedded in the text of an X article (LINK entities) are skipped, only the text stays.

Out of scope: an external page reader (e.g. Firecrawl) as a fallback for pages `trafilatura` cannot read. It needs a key,
costs money and sends addresses to one more service, so it is a separate decision.

Tests: `.venv/bin/pytest -q` → 101 passed (an X article with blocks, the author's comment above the article, a bare link =
an error also when fxtwitter is down, a page without an article = the description from meta, a screenshot does not lose its
own text with such a description, choosing the candidates and keeping the status when processing again). Also checked on the
live link from 21.11: 12,439 characters, the title of the article.
