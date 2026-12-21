# Stage 2 of the roadmap: the Chrome extension

A small Chrome add-on (Manifest V3) that sends the current page, the selected text or a screenshot of the visible part of
the tab to the existing `POST /capture`. It works with the current token (`CAPTURE_TOKEN`).
The current guide: [browser-extension.md](../guides/browser-extension.md).

What was built:

- `extension/`: the extension (no build step, plain JS files):
  - the toolbar button saves the selected text, or the page address when nothing is selected,
  - the right-click menu: save page, save link (on a link), save selection, save tab screenshot,
  - the keyboard shortcut Alt+Shift+S: a tab screenshot (change it in `chrome://extensions/shortcuts`),
  - the result on the icon: a green ✓ (disappears after 3 s) or a red ! with the error in the tooltip,
  - options: the server address and the token (stored only in this browser) and a "Test connection" button.
- The server: `/capture` accepts JSON `{"text": "...", "url": "...", "title": "..."}` as a save of type `text`.
  Claude describes only the fragment, the server does not fetch the whole page. A bad address (e.g. `chrome://`) is
  skipped and the text is saved anyway.
- A tab screenshot goes together with the full page address, so the server also fetches the full text of the article
  (as for an iPhone screenshot with an address). A link saved from the extension is merged with such a screenshot by
  stage 1 (the same address).

Tests: `.venv/bin/pytest -q` → 89 passed. Also a run in Chromium (Playwright) against a local server: saving a page, a
selection (with line breaks), a tab screenshot and a link, no token (opens the options), a wrong token (a red !), "Test
connection" in the options. All four saves reached the database.

## On the server

After merging to main (stage 2 needs the new server version for selections):

```bash
cd /opt/chilli && git pull && docker compose up -d --build
```

## Installing in Chrome

1. Clone the repository or update it (`git pull`).
2. Chrome → `chrome://extensions` → turn on "Developer mode" (top right corner).
3. "Load unpacked" → choose the `extension` folder of the repository.
4. Pin the chili icon (the puzzle icon on the toolbar → the pin next to Chilli).
5. The options open (or: right-click the icon → Options). Paste the token, i.e. the value of `CAPTURE_TOKEN` from
   `/opt/chilli/.env` (the same as in the Shortcuts), "Save", then "Test connection". It should say that the connection
   and the token work.

To read the token on the server without showing the rest of the file: `grep '^CAPTURE_TOKEN=' /opt/chilli/.env`.
Do not paste it into chats.

Updating the extension after changes in the repository: `git pull`, then the reload arrow next to Chilli in
`chrome://extensions`.

## What the tests did not check

- Real clicks in the right-click menu and on the icon: the test called the same functions directly. In real Chrome the
  click gives access to the tab (the `activeTab` permission); in the test a copy of the extension had wider permissions,
  because automation cannot "click" like a person.
- Working with a real server over HTTPS (the test used a local server over http).
- Pages Chrome does not let extensions into (`chrome://`, the Chrome store, the PDF viewer): screenshots and selections may
  not work there, and saving a page gets a 422 error for a `chrome://` address.
- Long selections: the server accepts up to 200 thousand characters, Claude gets the first 30 thousand.
