# Step 7: the weekly summary

No code on the server: a scheduled task in claude.ai asks the database through the "Chilli" MCP connector.
The current prompts: [digests.md](../guides/digests.md).

- The task: a weekly summary of finds, every Monday at 8:51, for the first time on 23.11.2026.
- What it does: `list_recent` for 7 days, merges duplicates, groups by subject, one sentence + a link per find,
  a "Worth coming back to" section and short statistics. Read only, it does not change statuses.
- Created 20.11.2026; in the conversation that set up the task Claude had access to Chilli (`list_recent` returned 11 saves).

## Confirmed

20.11.2026: running the task by hand from Scheduled went without problems, the scheduled run sees the Chilli connector.

## Changing the task

claude.ai → Scheduled → the task → edit the prompt. If the summary should mark saves as `przejrzany` (reviewed), that has
to be written in explicitly (the `set_status` tool).
