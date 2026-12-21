# Step 5: links (a Shortcut in the share sheet + fetching the content)

## What the server does (app/fetch.py, app/link_analysis.py, app/processing.py)

- A shared link: fetch the content -> Claude describes it (title, summary, kind, tags, service) -> embedding -> database.
  The full text (up to 200 thousand characters) goes to `content_text`; Claude gets at most 30 thousand characters.
- Regular pages: HTML -> article text with `trafilatura` (no menus or footers).
- Posts on X: `api.fxtwitter.com` (full text, long posts too; the post address goes to that service),
  and when it does not work, X's official oEmbed (only the beginning of a long post).
- A screenshot from the Action Button with a page address. Note (checked 20.11.2026): through "Get URLs from Screen"
  iOS gives only the domain in Safari, not the address of the page; the server does not fetch a bare domain (the text
  from the screenshot stays). Only sharing gives the exact link.
  When a full address does come: the description is from the screenshot, but `content_text` = the full text of the page.
  When the fetch fails, the text from the screenshot stays.
- When a link cannot be fetched (404, a block, no text), the error goes to `error` (retrying: docs/dev/04-przetwarzanie.md).

Checked live from a Mac on 20.11.2026: a post on X (8791 characters through fxtwitter) and an article on
support.claude.com (6925 characters).

## Building the Shortcut

1. Shortcuts → long-press the screenshot Shortcut → Duplicate → name **Chilli: link** (the header with the token comes
   along with the copy).
2. Remove the "Take Screenshot" block.
3. The (i) icon → turn on **Show in Share Sheet**; in "Receive … from Share Sheet" select **all types**
   (URLs alone are not enough for X: the Shortcut got empty input and the server answered 422 `input is empty`),
   and set "If there's no input" to **Stop**.
4. In "Get Contents of URL": Request Body **JSON**, remove the `image` field, add a field of type **Text**: key `url`,
   value "Shortcut Input".
5. The If block and the notification stay unchanged.

Test: Safari → Share → Chilli: link. When the Shortcut is not on the list: "Edit Actions" at the bottom of the sheet.

## Checking on the server

```bash
cd /opt/chilli
docker compose exec db psql -U chilli -d chilli -c "SELECT created_at, source_type, url FROM saves WHERE source_type = 'link' ORDER BY created_at DESC LIMIT 3"
```

In X share through "Share via…" (the system sheet). The server picks the first `https://…` address, also from text
with extra words. It has worked since 19.11.2026 22:36 UTC (a link from X saved).

Deployed 20.11.2026 07:10 UTC: three waiting links processed (X 8791 characters, Claude Help Center 6925, LinkedIn 648;
without logging in LinkedIn shows only a part of the post).
