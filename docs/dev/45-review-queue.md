# 45. Review queue and the "Weekly decisions" prompt

**Why.** The owner saves a lot but rarely decides: on the live instance 225 of 261 saves were still
`nowy`, 19 knowledge gaps waited as `candidate` and no reminder had ever been set. The daily and
weekly digests are read only by rule, so nothing asked for a decision. This adds one read-only MCP
call that gathers what waits for a decision, and a third prompt that asks yes/no questions and acts
only on the owner's answers.

## What was built

- `app/review.py`
  - `stale_saves(conn, limit, today)`: new SQL. Status `nowy`, saved at least 14 days ago (local
    date in `TIMEZONE`, like `from_archive`: saved exactly 14 days ago counts), best score in an
    active project at least 7, not from an own site (`own_project(s.url) IS NULL`, the SQL function
    every best list uses), not a hidden duplicate (`duplicate_of IS NULL`), and no reminder set.
    Ordered by best score desc, then oldest first. Returns the list columns plus `usefulness`,
    `age_days` and `projects` (scores and reasons in active projects).
  - `counts(conn, today)`: `count(*)` per section without the limit, plus `nowy_older_than_14_days`
    (every visible `nowy` save saved 14+ days ago, scored or not: the size of the backlog).
  - `review_queue(conn, limit, today)`: the four sections and `counts`. The other sections reuse
    `gaps.list_gaps(status="candidate")`, `recall.due_reminders` and `saves.list_failed`.
- `app/mcp_server.py`: `review_queue(limit=10)` (max 50 per section; `limit < 1` raises `ToolError`
  so the reason reaches the client). One sentence in the server instructions.
- `docs/guides/digests.md`: a third prompt, "Weekly decisions". It calls only `review_queue` until
  the owner answers, then `resolve_gap` (closed / open), `set_status` (`przejrzany`, `archiwum`,
  or `wykorzystany` for "used") and `retry_save`. The two digest prompts are unchanged.
- `docs/guides/mcp-clients.md`: the tool in the read table.

## Decisions

- The 14 days and score 7 are `recall.ARCHIVE_MIN_DAYS` and `ARCHIVE_MIN_SCORE`, so "forgotten but
  useful" means the same in "From the archive" and here. Unlike `from_archive` there is no upper
  age limit: an old undecided save is still undecided.
- A save with any reminder is left out of `stale_saves`: a future reminder is already a decision
  ("later"), and a due one is in `due_reminders`, so no save is asked about twice.
- The count queries repeat the WHERE clauses of the reused list functions instead of fetching
  everything; `tests/test_review.py` checks each total against data beyond the limit. The stale
  list and its count share one WHERE string.
- "No" on a failed save does nothing: archiving would not take it off `list_failed_saves`.
- `remind_save` is not part of the prompt, to keep the answers to yes/no.

No schema change and no new setting.

## Tests

`tests/test_review.py`: empty queue, stale ordering and fields, the 14-day and score-7 boundaries,
inactive projects, own site, hidden duplicate, other status and reminder exclusions, candidate gaps,
due reminders, failed saves, counts beyond the limit, and the tool's cap of 50. `tests/test_mcp.py`
checks the tool list, one call over JSON-RPC and the `ToolError` for `limit=0`.

```bash
.venv/bin/pytest -q
```
