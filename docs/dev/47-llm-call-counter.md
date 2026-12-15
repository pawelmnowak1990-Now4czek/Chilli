# 47. Model call counter by source

**Why.** Chilli runs on the owner's model key, and a good part of the calls happen in the background
where nobody sees them: rating RSS entries, project ratings, the nightly curator, the photos of X posts.
Until now nobody could say how many calls the RSS feeds cost. Now every call is counted per day and
per source, and `python -m app.doctor` shows the last 7 days.

## What was built

- **Table `llm_calls`** (`db/schema.sql`, `CREATE TABLE IF NOT EXISTS`, so existing instances get it at
  the next start): one row per `(day, source)` with `calls` (all calls, failed ones included) and
  `failed`. `day` is the owner's day in `TIMEZONE`, computed in Python, not the server's `current_date`.
- **`app/llm_usage.py`**: `record(source, failed)` (one upsert, `INSERT ... ON CONFLICT DO UPDATE`),
  `summary(conn)` (7-day sums per source) and `CountingProvider`, a thin wrapper around a provider.
- **`app/llm/factory.py`**: `get_provider(source="save")` returns the real provider wrapped in
  `CountingProvider`. Each `parse()` is counted once after it ends; an error is counted as failed and
  re-raised unchanged.
- **Sources** (plain text, so a new one needs no schema change):

  | Source | Where |
  | --- | --- |
  | `save` | describing a screenshot, link or text (`app/vision.py`, `app/link_analysis.py`), including photos attached to an X post |
  | `rating` | rating a save against the projects (`app/relevance.py`, also `app/rerate.py`) |
  | `rss` | rating feed entries (`app/feeds.py` `rate_entry`) |
  | `curator` | grouping and topic notes (`app/curator.py`, also the nightly run) |
  | `doctor` | the connection test in `python -m app.doctor` |

- **`app/doctor.py`**: a new line `model calls (7 days)`, read-only, shown also with `--no-llm`.

## Decisions

- **Counting never breaks a call.** A database error in `record` is logged and swallowed; the model's
  answer (or its own error) is what the caller gets.
- **One short connection per call.** A model call takes seconds and costs money, one INSERT beside it is
  negligible, and nothing is lost when the service stops. An in-memory batch would be cleverer and lossy.
- **X photos stay under `save`.** They go through the same injectable `analyze` function as screenshots
  in `app/processing.py`; a separate source would mean a new parameter through the processing chain.
- **One `parse()` is one call.** Retries and fallback models inside a provider are not visible here,
  so the real number of API requests can be a bit higher. The curator keeps its own count in
  `curator_runs.llm_calls`; both should agree for the curator.

## Reading the table

```sql
-- last 7 days per source
SELECT source, sum(calls) AS calls, sum(failed) AS failed
FROM llm_calls
WHERE day > current_date - 7
GROUP BY source
ORDER BY calls DESC;

-- per day
SELECT day, source, calls, failed FROM llm_calls ORDER BY day DESC, source LIMIT 50;
```

On the server: `echo "<query>" | docker compose exec -T db psql -U chilli -d chilli`.

## Tests

`tests/test_llm_usage.py` (counting per source, failed calls, a broken database, the 7-day window,
which source each caller asks for, the doctor line), `tests/test_schema_upgrade.py` (the table on an
existing database), `tests/test_doctor_cli.py` (the line in the real `--no-llm` run).
