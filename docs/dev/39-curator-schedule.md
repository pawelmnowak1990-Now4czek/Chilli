# 39. The nightly curator and TIMEZONE (stage 7d)

Stage 7d of the knowledge loop. Stage 7c ([34-curator.md](34-curator.md)) made the curator a command;
here it runs by itself once a night, opt-in, and "today" stops being hardcoded to Warsaw.
User guide: [docs/guides/curator.md](../guides/curator.md).

## What was built

**Settings** (`app/config.py`), all with defaults that keep existing instances as they were:

| Setting | Default | Meaning |
| --- | --- | --- |
| `CURATOR_ENABLED` | `false` | Start the nightly thread. Off: the service behaves exactly as before. |
| `CURATOR_TIME` | `03:30` | Local time of the run, `HH:MM`. |
| `TIMEZONE` | `Europe/Warsaw` | IANA zone for the run, reminders, the archive window and export file names. |

Both new values are checked when the settings are read: an unknown zone or a bad time stops the
service at startup with a message naming the setting. `tzdata` is in requirements, so zone names work
even in an image without system zone files.

**Scheduler** (`app/curator_schedule.py`). A daemon thread, like the RSS poller, started from the
lifespan only with `CURATOR_ENABLED=true`. Every 5 minutes (first check 2 minutes after startup) it
computes the last *slot*: the most recent `CURATOR_TIME` in `TIMEZONE`, as a UTC moment. The slot is
handled once:

1. already handled = stored in the new one-row table `curator_schedule`, or any `curator_runs` row
   started at or after the slot (a run by hand, or a run killed half way);
2. nothing new (`curator.has_work`) = store the slot, no model call, no `curator_runs` row;
3. otherwise store the slot first, then one `curator.run` within `CURATOR_MAX_TOPICS`.

Storing the slot before the run means a failing or killed run is retried the next night, never in a
restart loop. Why slots and not "every 24 h": an interval counts from startup, so deploys would move
and add runs. With slots a restart costs nothing, and a server down at night catches up exactly once.

`has_work` counts only saves **no grouping call has seen** (no `curator_offers` row). Saves that were
offered and fit no topic would otherwise trigger one grouping call every night for the same answer;
they still ride along whenever new saves arrive, because the grouping prompt takes the never-offered
first and then the oldest offered.

**Lock** (`app/curator.py`). `run()` takes `pg_try_advisory_lock(7420001)` on its own autocommit
connection and releases it at the end; a killed process releases it with its connection. A second run
raises `CuratorBusy` before writing anything: the scheduler logs it, `--apply` prints a message and
exits with 1. One uvicorn worker runs the thread, so the lock is for the nightly run versus a run by hand.

**TIMEZONE everywhere.** `recall.local_today` (was `warsaw_today`), the archive window, `set_status`
clearing due reminders, the export's file-name date, demo data and the `remind_save` description now
use the setting. In SQL it is a bound parameter (`AT TIME ZONE %(tz)s`), not text pasted into the query.

**Doctor** (`app/doctor.py`): a `TIMEZONE` line, and a `curator` line: off, or the schedule plus the
last run (age, model calls), WARN on its error or on a run that started over 6 hours ago and never
finished. An old last run alone is not a warning, because idle nights leave no row.

**Setup and docs.** `setup.sh` asks for the zone (default: the server's own, from `/etc/localtime`,
else UTC) and whether to turn the nightly run on (default no). `.env.example`, the configuration
table, the README and a new guide `docs/guides/curator.md`.

## Clock changes

Python compares two datetimes with the same `tzinfo` by wall-clock time, so both sides go to UTC first.
On the night clocks go forward a slot that does not exist (02:30 on 28.03.2027 in Warsaw) runs an
hour later on the clock; on the night they go back a slot that happens twice runs on its first
occurrence. Tests walk both nights in 10-minute steps and check one slot per night.

## How to run and check

```bash
.venv/bin/pytest -q tests/test_curator_schedule.py        # the scheduler, the lock, has_work
.venv/bin/pytest -q                                        # everything
docker compose exec api python -m app.doctor --no-llm     # on a server: the curator line
```

After a few nights with `CURATOR_ENABLED=true`, `curator_runs` should show at most one row per night,
started a few minutes after `CURATOR_TIME`, with `llm_calls` at most `CURATOR_MAX_TOPICS`, and no rows
on nights without new saves.
