# 40. No duplicate links, full X posts (0.3.0)

Two bugs seen on a live instance, fixed together in 0.3.0.

## Duplicates

**What happened.** The same link ended up as several saves (one address up to eight times in two
days) and the same X post as three screenshots taken within six seconds.

**Cause.** `POST /capture` with a link always inserted a new row: nothing looked for an earlier save of
the same address. Some repeats were the same page saved again a day later; some came in pairs exactly
10 seconds apart, which looks like an automatic resend (the extension has no retry, the sender of those
pairs is not confirmed). The fix covers both: whoever sends the link again gets the existing save. `app/dedupe.py` only paired a screenshot with a link, never a
screenshot with another screenshot, and it ignores bare domains (`normalize_url` returns None for them).

**What was built.**

- `app/link_key.py`: `link_key(url)`, the key that says two links are the same save. It ignores
  http/https, `www.`/`mobile.`, letter case of the host, default ports, the trailing `/`, the
  `#fragment` and tracking parameters (`utm_*`, `fbclid`, `gclid`, `si`, ...; on X also `s`, `t`,
  `ref`). An X post has one key per status id (`x.com/status/<id>`) whatever the form: `/i/status`,
  `/i/web/status`, `twitter.com`, `fxtwitter.com`, `vxtwitter.com`.
- `db/schema.sql`: new column `saves.url_key` with an index (additive, no unique constraint: a
  unique index would stop startup on an instance that already holds duplicates).
- `app/saves.py` `insert_link`: one place every link goes through (`/capture`, X bookmarks, RSS
  entries). It looks for the oldest visible link with the same key and returns it instead of
  inserting. If that save failed processing (`error` set), the error is cleared and it is processed
  again: saving a broken link again is the retry. Concurrent saves of one link are serialised with
  `pg_advisory_xact_lock` on the key, so the second one waits and finds the first row. Links from
  before 0.3.0 (no `url_key` yet) are still found: the key is computed in Python and stored on a match.
- `/capture` answers 202 with the existing id for a repeated link and does not schedule processing
  again (no second model call).
- `app/dedupe.py` `earlier_screenshot`: a screenshot with the same full page URL as one taken at most
  `SCREENSHOT_WINDOW_MINUTES` (10) earlier is hidden under it (`duplicate_of`), or under the link the
  earlier one is already hidden under. Bare domains are still ignored.

**Duplicates from before 0.3.0.** `app/merge_duplicates.py`, a one-time command. Nothing is deleted:
in each group the oldest save stays visible (for links, the oldest processed without an error), the
others get `duplicate_of`. The kept save gets the union of tags, all notes joined, the furthest status
(when its own is still `nowy`) and the earliest reminder. Feed entries, X bookmarks, knowledge gaps,
screenshots hidden under a duplicate and a topic (when the kept save has none) are repointed. One
transaction, all or nothing; running it again finds nothing.

```bash
# preview: lists the groups, writes nothing
docker compose exec api python -m app.merge_duplicates
# backup first (deploy/backup script), then
docker compose exec api python -m app.merge_duplicates --apply
```

Not run on production as part of this change: it is the owner's call after looking at the preview.

Known limit: `get_topic` lists a topic's saves without a `duplicate_of` filter, so a save already in
a topic that the merge hides can still show in that topic until the curator rewrites it.

## X posts with only a caption

**What happened.** A saved X post kept one line, its caption (in the style of "here is the prompt"),
while the content was in the attached image.

**Cause.** The fetch worked: that line *is* the post text. The content was in the attached photo, and
in the first case the post was a reply in the author's own thread, whose start was in the previous
post. `_fetch_x_post` took only `tweet.text` and ignored photos, the thread and the quoted post.

**What was built.**

- `app/fetch.py`: from fxtwitter, the post now also brings the earlier posts of the author's own
  thread (up to 3, above the post), the quoted post (below) and the addresses of the attached photos
  (`FetchedPage.image_urls`, `?name=large`). When fxtwitter fails, the vxtwitter API, then X's oEmbed.
  More address forms are recognised as posts (`/i/web/status`, fxtwitter/vxtwitter/fixupx links).
  `download_image` downloads a photo with the same address checks and size limit as a page.
- `app/processing.py`: for a link with `image_urls`, up to `X_POST_IMAGES` (default 4) photos are
  shrunk to WebP and read with the same vision model as screenshots; the text is appended as
  `[Image N]` blocks. A photo that fails is skipped; a post with neither text nor readable photos
  ends with the usual "only a link" error.
- New setting `X_POST_IMAGES` (`0` = as before: post text only).

Existing saves are not refetched automatically. A chosen post can be processed again with
`docker compose exec api python -m app.reprocess --apply <id>` (status and note stay).

## Version

0.3.0: `app/__init__.py` `__version__` (shown in `/docs` and in the fetch User-Agent), README status,
browser extension manifests (already 0.3.0), and `MARKETING_VERSION` of the Safari/iOS app (was 1.0,
separate commit). Caution: if 1.0 has already been uploaded to App Store Connect, a build with 0.3.0
will not be accepted as a newer version; then revert that commit before the next upload.

## Tests

`tests/test_link_key.py`, `tests/test_link_repeats.py` (repeats, variants, retry of a failed link,
six concurrent saves give one row, screenshot repeats, the merge, schema over a database with
duplicates), `tests/test_fetch_x.py` (photos, thread, quote, vxtwitter, processing of photos).

```bash
.venv/bin/pytest -q
```
