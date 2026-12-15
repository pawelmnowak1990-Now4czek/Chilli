# 43. Failed saves over MCP

**Why.** A save whose processing fails (page down, model error, a link with no readable content)
keeps its input and gets the reason in `saves.error`. Retrying already worked, but only in two ways
the assistant could not reach: saving the same link again (`saves.insert_link` clears the error and
processes it again, see [40-dedupe-x-posts.md](40-dedupe-x-posts.md)) or
`python -m app.reprocess --apply <id>` on the server. Nothing showed which saves had failed. This adds
the MCP surface; the processing itself is unchanged.

## What was built

- `app/saves.py`
  - `list_failed(conn, limit)`: `WHERE error IS NOT NULL AND duplicate_of IS NULL ORDER BY created_at DESC`,
    returning id, created_at, source_type, url, title, error. Hidden duplicates are left out: what
    they hold lives in the save they duplicate.
  - `claim_retry(conn, save_id)`: one `UPDATE ... SET error = NULL WHERE id = ... AND error IS NOT NULL
    AND duplicate_of IS NULL RETURNING id`. Check and clear in one statement, so two retries of the
    same save at once cannot both start; the second is refused. If the service restarts before the
    retry runs, the save (no error, no `processed_at`) is picked up by the startup backlog
    (`list_pending`).
  - `retry_refusal(conn, save_id)`: the reason a claim was refused (no such save, hidden duplicate,
    no error / retry already running).
- `app/mcp_server.py`
  - `list_failed_saves(limit=20)` (max 100).
  - `retry_save(save_id)`: claims the save, then runs the existing `app.reprocess.reprocess` in a
    daemon thread (the same pattern as `save_feed_entry`) and answers `{"id", "status": "retrying"}` at
    once. Status and note stay. On success the save leaves `list_failed_saves`; if it fails again,
    `process_save` writes the new error and it comes back on the list.
  - A refusal raises `ToolError`, not `ValueError`: the MCP library passes only a `ToolError`'s text
    to the client, other exceptions become a generic "Error executing tool".
  - One paragraph in the server instructions names both tools.
- `docs/guides/mcp-clients.md`: both tools in the tool tables.

No schema change and no new setting.

## Tests

`tests/test_failed_saves.py` (ordering, duplicates and processed saves left out, the limit, a retry
that clears the error, a retry that fails again and keeps the new error, refusals for a processed
save, a hidden duplicate and an unknown id, a second claim of the same save). The background
thread runs at once and the model, fetch and embedding are replaced. `tests/test_mcp.py` checks the
tool list and one call of each tool over JSON-RPC.

```bash
.venv/bin/pytest -q
```
