# RSS subscriptions rated against projects

The request (24.11.2026, an idea from an analysis of Karakeep): RSS feeds as a source, but only entries rated 7+ for the
owner's projects reach the morning review.

What was built:

- `db/schema.sql` (added): `feeds` (address, title, `active`, last fetch and error) and `feed_entries` (an entry: address,
  title, description without HTML, rating, `save_id` once saved).
  Entries deliberately do not go to `saves`: that table holds only things the owner picked, so search, `top_saves` and the
  weekly summary are not flooded with blogs.
- `app/feeds.py`:
  - adding a feed remembers its current entries but rates only the 5 newest,
  - every `FEED_POLL_HOURS` hours (default 6, `0` turns it off) a thread in the service fetches the active feeds one by one;
    at most 20 new entries per feed at a time, the rest is marked as seen,
  - the rating uses only the title and description from the feed (`app/relevance.py`), without fetching the page and without
    an embedding. That saves memory on the VPS and tokens,
  - saving an entry creates a regular save of type link, processed like a link from the phone.
- MCP: `add_feed(url)`, `list_feeds`, `set_feed_active(url, active)`,
  `feed_highlights(days=1, min_score=7, limit=10)`, `save_feed_entry(entry_id)`.

Memory: the thread runs in the same process as the service (a separate process would load the embedding model a second time),
and `feedparser` is pure Python. The extra memory was not measured; to be checked after the deployment with `docker stats`.

Cost: every new entry is one short Claude call (title, description, the list of projects).
With 10 feeds of a few entries a day that is a few dozen calls a day.

Adding a feed: in a conversation with Claude, "add the feed https://.../feed to Chilli". The address must be the address of
the feed (RSS or Atom), not of the blog's home page.
