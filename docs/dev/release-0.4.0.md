Chilli 0.4.0: sharper search, failed saves you can retry, a weekly decisions queue and a model call counter.

## What's new since 0.3.1

- **Search filters.** `search_saves` takes optional filters that must all hold: `kind`, `source_type` (`screenshot`, `link`, `text`), `tag`, `project` with `min_score`, `days`, and `since` / `until` dates in your `TIMEZONE`. A wrong value (unknown project, malformed date) is an error with a readable message, not an empty result. The `status` filter is now applied before the result limit, so a matching save ranked low is no longer missed. Details: `docs/dev/42-search-filters.md`.
- **Failed saves over MCP.** `list_failed_saves` shows saves whose processing failed and why; `retry_save` runs one again in the background. Details: `docs/dev/43-failed-saves-tools.md`.
- **Review queue and a "Weekly decisions" prompt.** `review_queue` gathers what waits for a decision: useful saves still `nowy` after 14 days, knowledge gap candidates, due reminders and failed saves. The new prompt in `docs/guides/digests.md` asks yes/no questions and acts only on your answers. Details: `docs/dev/45-review-queue.md`.
- **API docs off in production.** `/docs`, `/redoc` and `/openapi.json` need no token, so on a public server they showed the whole API and the version. They are now off when `ENV` is `production` or `prod`. The new `API_DOCS` setting (`true` / `false`) overrides it. Details: `docs/dev/44-api-docs-off.md`.
- **Page text on `/capture` (server side).** `/capture` accepts optional `page_text` and `title` next to the link, and processing falls back to that text when the server cannot read the page (HTTP 403, logins, paywalls). The browser extension does not send it yet. Details: `docs/dev/46-capture-page-text.md`.
- **Model call counter.** Every model call is counted per day and per source (describing saves, project ratings, RSS, the curator, the doctor test), and `python -m app.doctor` shows the last 7 days. Details: `docs/dev/47-llm-call-counter.md`.

## Upgrade from 0.3.x

```bash
git pull
docker compose up -d --build
docker compose exec api python -m app.doctor --no-llm
```

- **Database:** one new table, `llm_calls`, created automatically at the next start. No changes to existing data.
- **`.env`:** one new optional key, `API_DOCS`. Leave it out to keep the automatic behaviour. If your server runs with `ENV=production` or `ENV=prod` and you still want `/docs`, set `API_DOCS=true`.
- **Browser extension:** no code changes since 0.3.0, only the version number. `chilli-extension-0.4.0.zip` is attached to the release automatically.

Earlier notes: [release-0.3.1.md](release-0.3.1.md).
