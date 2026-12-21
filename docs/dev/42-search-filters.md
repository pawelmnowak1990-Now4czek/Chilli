# 42. Search filters

`search_saves` could narrow results only by `status`. An assistant looking for "the tool for
project X I saved this week" had to search broadly and sort through the results itself.

## What was built

- `app/search.py` `search_saves` and the `search_saves` MCP tool take optional filters, all of
  which must hold:
  - `kind`: a stored kind value (`pomysł`, `artykuł`, `narzędzie`, `produkt`, `inne`);
  - `source_type`: `screenshot`, `link` or `text`;
  - `tag`: one tag, any letter case, with or without `#` (tags are stored lowercase);
  - `project` and `min_score` (default 1): only saves rated at least `min_score` for that project,
    name in any letter case, the same match as `top_saves`;
  - `days`: the last N days, as in `list_recent` and `top_saves`;
  - `since`, `until`: ISO dates (`YYYY-MM-DD`), both days included, counted in the owner's time
    zone (`TIMEZONE`).
- The query starts with an `eligible` CTE: visible saves (`duplicate_of IS NULL`) that pass every
  filter. The full-text and the vector list are both cut to it before their `LIMIT 50`.
- The `status` filter moved into `eligible` too. Before, it was applied after each list's
  `LIMIT 50`, so a matching save that ranked below 50 others with a different status was never
  returned. The same would have happened to every new filter.
- A screenshot hidden under a link still counts for the link, and the filters are checked on the
  link (the save that is shown).
- A wrong filter is an error, not an empty result: an unknown kind, source type or project, a
  malformed date, `days` below 1, `min_score` outside 1-10, or `min_score` above 1 without
  `project`. Otherwise an assistant that mistyped a value would tell the owner nothing was saved.
- The MCP SDK (`mcp` 2.3.0) sends only "Error executing tool search_saves" for a plain
  `ValueError`. The tool turns these filter errors into `ToolError`, so the client gets the message
  (for example "no such project 'X'; list_projects gives the list") and can correct the call. The
  other tools do the same since [48-code-audit.md](48-code-audit.md).
- The tool description lists every filter and says that they narrow the search itself;
  `docs/guides/mcp-clients.md` is updated.

No schema change. A call without the new parameters returns what it returned before, except that
`status` now also finds matches that ranked below the first 50.

## Tests

`tests/test_search.py`: each filter alone, the date range edges in the owner's time zone, the
combination kind `narzędzie` + project + `days=7`, 60 closer non-matching saves with the match still
found (for `kind` and `status`), the hidden-screenshot case, bad values. `tests/test_mcp.py`: the
filters over MCP, the error messages and the tool description.

```bash
.venv/bin/pytest -q
```
