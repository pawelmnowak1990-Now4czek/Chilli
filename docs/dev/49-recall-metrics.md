# 49. Measuring recall

**Why.** "Recall matters more than saving" is the main principle of Chilli, but nothing could show whether it
works: the server did not count what assistants ask for, and `saves.status` holds only the current value,
so nobody knew when a save was decided on.

## What was built

- Table `tool_calls` (day, tool, client, calls, failed) and `app/tool_usage.py`: an MCP middleware counts
  every `tools/call`, refused ones included. Connecting and listing tools do not count. A name that is not a
  Chilli tool goes under `unknown`. `client` is the program name from the User-Agent header. No questions,
  arguments or answers are stored. A database error never breaks the tool.
- Table `status_log` (save, when, old status, new status), written by `search.set_status` in the same
  transaction as the change. Setting the same status again, or only a note, adds nothing.
  `app.merge_duplicates` does not log: merging is not a decision.
- `python -m app.doctor`: the line `assistant tool calls (7 days)`.

Both tables are created at the next start. No new setting, no change to existing data.

## Decisions

- **A log, not a `status_changed_at` column.** The question is whether a save got its first decision within
  14 days, and a column would keep only the last one.
- **The middleware interface is provisional** in `mcp` 2.3.0 (pinned). When updating `mcp`, run
  `tests/test_tool_usage.py`: it goes through the real server over HTTP.

## Reading the numbers

A scheduled digest calls tools too (`list_recent`, `top_saves`, `from_archive`, `due_reminders`,
`feed_highlights`). Questions asked in a conversation show as `search_saves`, `get_save` and `get_topic`.

```sql
SELECT client, tool, sum(calls) AS calls, sum(failed) AS failed
FROM tool_calls WHERE day > current_date - 14 GROUP BY client, tool ORDER BY calls DESC;

-- saves rated 7+ and how many got a decision within 14 days (only saves made after this was deployed)
SELECT count(*) AS saves,
       count(*) FILTER (WHERE EXISTS (SELECT 1 FROM status_log l WHERE l.save_id = s.id
                                      AND l.changed_at < s.created_at + interval '14 days')) AS decided
FROM saves s
WHERE s.duplicate_of IS NULL
  AND s.created_at BETWEEN '<day of the deployment>' AND now() - interval '14 days'
  AND EXISTS (SELECT 1 FROM save_projects sp WHERE sp.save_id = s.id AND sp.score >= 7);
```

There is no history from before the deployment, so the second query says something after about four weeks.

## Tests

```bash
.venv/bin/pytest -q tests/test_tool_usage.py tests/test_schema_upgrade.py
```
