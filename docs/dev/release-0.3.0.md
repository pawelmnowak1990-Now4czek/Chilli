Chilli 0.3: no duplicate links, full X posts, a nightly curator and Safari.

## What's new since 0.2.0

- **No duplicate links.** Saving a link you already have returns the existing save instead of a new one (same page with `www.`, a trailing `/`, `#fragment` or tracking parameters like `utm_*`; an X post in any form, `twitter.com`, `/i/status`, `fxtwitter.com`...). Saving a link that failed before retries it. Two screenshots of the same page within 10 minutes become one.
- **Full X posts.** A saved post now keeps the author's earlier posts in the thread, the quoted post and the text read from attached photos (up to `X_POST_IMAGES`, default 4; each photo is one model call, `0` turns it off). Falls back to vxtwitter when fxtwitter does not answer.
- **Nightly curator.** With `CURATOR_ENABLED=true` the topic notes are rewritten once a night at `CURATOR_TIME` (default 03:30). Nights with nothing new cost nothing; a server that was down catches up once.
- **`TIMEZONE` setting** (IANA name, e.g. `Europe/Warsaw`) for reminders and the curator hour; it replaces the hardcoded zone.
- **Safari and iOS.** The extension runs in Safari on Mac, iPhone and iPad (a popup where there are no menus), and the Chilli app for iPhone adds a Share sheet extension for text, links, photos and screenshots. The app takes the server and token once for both. The App Store version is not out yet; until then build it from `safari/` (docs/dev/38-safari.md).
- **Prompt audit.** MCP tool descriptions match what the tools really return; the curator note is measured before and after on real topics.

## Upgrade

```bash
git pull
docker compose up -d --build
docker compose exec api python -m app.doctor --no-llm
```

The new column is added at startup. New optional `.env` keys (see `.env.example`): `TIMEZONE`, `CURATOR_ENABLED`, `CURATOR_TIME`, `CURATOR_MAX_TOPICS`, `CURATOR_MODEL`, `X_POST_IMAGES`.

**Duplicates saved before 0.3.0** stay as they are until you merge them once. Nothing is deleted: the extra copies are hidden under the oldest one.

```bash
docker compose exec api python -m app.merge_duplicates            # preview, writes nothing
bash deploy/backup.sh                                              # backup first
docker compose exec api python -m app.merge_duplicates --apply
```

**Older X posts** keep their old, shorter text. To fetch them again with threads and photos, pass their ids to `python -m app.reprocess --apply <id> ...` (each post is 2 to 6 model calls).

The browser extension changed (Safari support, popup): `chilli-extension-0.3.0.zip` is attached to the release automatically.

MIT licensed.
