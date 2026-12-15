# 46. Page text on /capture (server side)

**Why.** Some link saves fail because the server cannot read the page: HTTP 403 (reddit, allegro,
lovable), pages behind a login or a paywall, "no article text found". The browser extension already
sees the page text. This step is the server half: `/capture` accepts that text and processing falls
back to it. Making the extension send it is a later step.

**What was built.**

- `app/capture.py` `CaptureLink`: two optional fields next to `url`. `page_text` (at most 200,000
  characters, longer = 422; only whitespace = none) and `title` (whitespace = none, cut to 500
  characters rather than refusing the save, since it is only a hint). The text field is called
  `page_text`, not `text`, because `_has_text_field` sends any body with `text` to the selection path.
  A body with only `{url}` (phone shortcuts, older extensions) is handled exactly as before.
- `app/saves.py`: `insert_link` and `insert_capture` store them in the existing `saves.page_text`
  and `saves.title` columns; no schema change. Saving again a link whose processing failed (the retry
  path from 0.3.0) also stores the new text and title (`coalesce`, so a retry without them keeps the
  stored ones). A save that is processed or still waiting is not touched. `get_save` now also returns
  `page_text`.
- `app/processing.py` `_process_link`: the server fetch runs first, unchanged. The stored text is used
  only when the fetch raises `FetchError`, returns a `partial` page (only a loose extract or the meta
  description), or holds only links (`fetch.is_only_links`, e.g. an X post whose photo has no readable
  text). With a partial page, its own title and author are kept. Stored text that is empty or only
  links counts as none, and then the `FetchError` goes to the `error` column as before.
- Title: the browser's `title` is passed to the model as the page title only when the page gave none
  (failed fetch, or a page without a title in its metadata). The saved title is always the model's, as
  for every other save; until processing finishes (or when it fails) the row shows the browser's title.
- Untrusted content: the browser's text takes the same path as a fetched page, `link_analysis.analyze_page`,
  whose system prompt carries `app/untrusted.py`. There is no separate prompt for it.
- After a successful save, `page_text` and `content_text` hold the text that was used: the fetched page
  when the fetch worked (the browser's copy is overwritten), the browser's copy otherwise.
- `docs/guides/browser-extension.md`: a table of the `/capture` request shapes with the new fields.

**Known limits.**

- The fallback reads whatever is in `saves.page_text`. For a link reprocessed with `app.reprocess`
  that can also be the copy fetched on an earlier run, which is then described again instead of an
  error. That copy came from the same page, so it is treated the same.
- The browser's text is what the owner saw, including anything a logged-in page shows only to them;
  it is stored on the owner's own server like any other save.

**How to run the tests.**

```bash
.venv/bin/pytest -q tests/test_capture.py tests/test_processing.py tests/test_link_repeats.py
```

**Try it** (on your own instance, with a page the server cannot fetch):

```bash
curl -s -X POST https://chilli.example.com/capture \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"url": "https://www.reddit.com/r/selfhosted/", "page_text": "Text copied from the page", "title": "r/selfhosted"}'
```
