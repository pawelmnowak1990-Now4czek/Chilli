# "You already have something on this" in the browser extension

The request (24.11.2026, an idea from Recall's "Augmented Browsing"): the extension shows 1-3 saves related to the open page,
so that a save comes back at the right moment and not once a day.

What was built:

- `POST /related` (`app/related.py`), the same token as `/capture`. Body: `{"url": ..., "title": ...}`.
  The answer:
  - `already_saved`: saves of the same page (the address after normalization from `app/dedupe.py`),
  - `related`: up to 3 saves close in meaning to the page title, without the archive and hidden duplicates.
  Only the id, title, address, date and kind, no summaries or content: until now the token in the extension was only for
  saving, and now it also allows learning the titles of saves.
- The threshold `RELATED_MAX_DISTANCE` (default 0.15) in `.env`. Chosen on 29 saves from the server: the title of a save as a
  query against the embeddings of all saves. Pairs on the same topic (SEO with SEO, two texts about Anthropic) came out at
  0.07-0.13, while random pairs of saves have a median of 0.19 and a 25th percentile of 0.17.
  At 0.15 loose associations such as "a data science cheat sheet" → "SEO tactics" (0.164) drop out.
  A second trial with real page titles (`<title>`, with endings such as "| Claude Help Center"): pages saved in Chilli came
  out 0.06-0.135 from their own save, and 8 pages from outside the database had the nearest save at a distance of
  0.135-0.215. Only an Anthropic article about agents fell under the threshold (nearest: Claude Academy 0.135), which makes
  sense. When there are too few hints, raise it to 0.17; when there are too many accidental ones, go down to 0.13.
- Extension 0.2.0 (`extension/`):
  - after opening a page and switching a tab it asks `/related` (it remembers results for 10 minutes per address);
    on sites like X and LinkedIn it also reacts to a change of address without a reload and to a late title, and an answer
    for a page you have already left is skipped,
  - the red `!` after a save error stays until you go to another page (a hint does not cover it),
  - an orange number on the icon = how many related saves, a blue dot = this page is already in Chilli, titles in the tooltip
    on the icon,
  - a list with links: the right-click menu "Related saves in Chilli" or Alt+Shift+R,
  - clicking the icon still saves in one move (no popup),
  - it can be turned off in the options; incognito tabs and the address of your own server are skipped.
  - a new permission `tabs` (the address and title of a tab without clicking the extension).

Privacy: the address and title of every visited page go to your own Chilli server (in the request body, so they do not reach
the nginx log). Nowhere else. The embedding is computed by the local model on the server.

Updating after the server is deployed: `git pull` in the checkout, then the reload arrow next to Chilli on the browser's
extensions page. The browser asks for the new permission (access to tabs).

Checked automatically: the extension in Chromium with Playwright and a fake server (the number on the icon, the tooltip, the
list with links, turning it off in the options, a page changing its address with pushState, the red `!` after switching
tabs). Not checked: other browsers and real pages.
