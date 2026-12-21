# Page content: better extraction and a copy of the page with every save

The request (24.11.2026, ideas from an analysis of Karakeep): check whether article text can be extracted better (Karakeep
uses Defuddle), and make sure that the full text of a page always reaches the database.

## Comparing the extractors

16 addresses, 14 of which could be fetched (spidersweb: 404, Hacker News: 419): all non-X addresses from the database on the
server plus typical articles (blogs, Medium, documentation, Polish portals). The HTML was fetched once from a Mac, words
counted after converting to text. Defuddle in Python is `pydefuddle` 0.1.0 (one release, April 2026); the original is in
JavaScript, and Node in the image means a few hundred MB more, so it was ruled out from the start.

| Page | trafilatura (Markdown) | pydefuddle |
| --- | --- | --- |
| LinkedIn, a post | 390 | 70 |
| pracuj.pl, a job offer | 571 | 731 (extra: a terms banner, "go to…") |
| support.claude.com, an article | 1139 | 1208 |
| academy.claude.com | 222 | 0 |
| paulgraham.com | 12298 | 12316 |
| martinfowler.com | 6479 | 6783 |
| simonwillison.net | 904 | 1174 (extra: a list of posts in the series, the footer) |
| anthropic.com, an article | 2716 | 2751 |
| Medium | 2215 | 2263 |
| bankier.pl | 967 | 1000 |
| blog.cloudflare.com | 2591 | 2598 |
| stripe.com, the blog | 2369 | 2399 |

Conclusion: trafilatura stays. On two pages pydefuddle gave nothing or almost nothing, and the extra words on the others are
mostly menus, banners and lists of posts. readability-lxml did worse than both.

Short saves on the server do not come from the extractor: LinkedIn from a Mac gives 3061 characters (the post with comments),
and fetched from the server 648 (the post alone), because the service shows a different page to a VPS address.
pracuj.pl from the server starts with the message "we do not support your browser"; that too is the answer of the service, not
an extraction error.

## What changed

- `app/fetch.py`: article text is extracted as Markdown (`output_format="markdown"`), so subheadings (`##`), list items and
  tables stay, and paragraphs are separated by a blank line. In Markdown trafilatura puts a backslash before `_`, `*`, `[`,
  `]` and `#` (`ROW\_NUMBER`); we remove it, so that names from SQL and code can be searched. Code fragments in backticks are
  left alone (there `\d+\.` is content).
- `db/schema.sql` (added): `saves.page_text`, a copy of what the server fetched from the save's address.
  - a link: the same content as `content_text`,
  - a screenshot with a full address: always, also when the page gave only a scrap or the description from meta (then
    `content_text` keeps the reading of the screenshot, and the scrap goes only to `page_text`),
  - processing again when the page did not answer does not delete the old copy.
  - selected text from the browser: we still do not fetch the page (the fragment is what should be saved).
- `get_save` over MCP returns `page_text` when it differs from `content_text`.
- `app/refetch.py`: filling in the copies for old saves (links: a copy inside the database without the network, screenshots
  with an address: one fetch of the page, without Claude).

After the deployment:

```
cd /opt/chilli
docker compose exec api python -m app.refetch           # preview
docker compose exec api python -m app.refetch --apply
```

Not done: an HTML archive and screenshots of whole pages (Karakeep runs Chrome for that, too heavy for this VPS). Old links
stay in the old text format until they go through `app.reprocess`.
