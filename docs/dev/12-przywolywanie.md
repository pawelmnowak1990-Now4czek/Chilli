# Recall: "From the archive" and reminders

The request (24.11.2026, ideas from an analysis of Recall/Readwise/Raindrop): Chilli should bring up forgotten saves in the
morning review by itself, and remind about a given save on a chosen day.

What was built:

- `db/schema.sql` (added): `saves.remind_at` (a date, not an hour) and a partial index.
- `app/recall.py`:
  - `from_archive`: saves from 14-56 days ago, with the status `nowy`, rated 7+ in an active project, without hidden
    duplicates. Ordered by `md5(id || date)`: the same saves on the same day, different ones the next day, without
    remembering in the database what was already shown.
  - `set_reminder`: the due day = today's date in the owner's time zone + N days. We count by the date, so that a reminder
    set in the evening lands in the morning review of the right day. `days = 0` clears the reminder.
  - `due_reminders`: saves due today or earlier. They stay on the list until the owner reacts: `set_status` clears
    `remind_at` when the date has already passed, or always with `wykorzystany` and `archiwum`. A reminder for the future
    survives a plain `przejrzany`, because the AI changes the status in passing in other conversations.
- MCP: `from_archive(limit=2)`, `remind_save(save_id, days=7)`, `due_reminders(limit=20)`;
  `get_save` also returns `remind_at`.

The daily summary (a task in claude.ai) calls `from_archive` and `due_reminders` and shows them in separate sections. The
task is changed only after the deployment, because these tools do not exist before it.

Note: the data on the server starts on 19.11.2026, so "From the archive" will be empty until about 3.12.2026. That is not a
bug.
