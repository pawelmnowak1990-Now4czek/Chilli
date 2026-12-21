# 48. Code audit

The whole repository read once, with the test suite, linters (ruff, vulture, shellcheck, pip-audit) and
read-only statistics from a running instance. Only defects with proof were fixed; each fix has a test
that failed before it.

## Fixed

- **"The same page" had two definitions.** `app/dedupe.py` kept its own list of tracking parameters next
  to `app/link_key.py`. A post imported from X bookmarks (`x.com/i/status/1`) was not recognised on its
  page (`x.com/someone/status/1`), and `?t=1` and `?t=2` of a forum counted as one page, so a
  screenshot could be hidden under an unrelated link. `normalize_url` now uses `link_key`.
- **A save was offered as the answer to a gap about itself.** The curator's "this save is out of date" is
  always close in meaning to that save. Both matching queries in `app/gaps.py` now leave it out. Gaps
  matched before the fix keep their wrong candidate until they are resolved or reopened.
- **The 5 MB page limit was checked after the whole file was in memory.** `app/fetch.py` now reads the
  body in pieces and stops at the limit.
- **Errors reached the assistant without a reason.** The MCP SDK hides the text of ordinary exceptions, so
  most tools answered only "Error executing tool". `_in_thread` in `app/mcp_server.py` passes on the
  messages about the client's own input.
- **An unknown `status` filter gave an empty list** in `search_saves` and `list_recent`. It is an error now,
  like the other filters.
- **Hidden duplicates showed in topic notes and project counts.**
- **Topic notes with the same file name overwrote each other in the export** (names in a non-Latin script).
- **Photos with an EXIF rotation were stored sideways.**
- **A U+0000 character in a text or page made the save fail.**
- **Backups were readable by every user of the server** (`deploy/backup.sh`, now mode 600). Files made
  before keep their old mode: `chmod 600 /opt/chilli-backups/*`.
- **The prompt in `install-with-ai.md` told the assistant to replace a leaked `POSTGRES_PASSWORD` in `.env`
  only**, which locks Chilli out of its database. The install guides also list the time zone and topic
  notes questions, and no longer promise HEIC photos.
- A feed that is down logs one line instead of a traceback; `setup.sh --help` shows its whole text; stale
  statements in the README and the install guide.

## Run

`.venv/bin/pytest -q`. No schema change, no new setting.
