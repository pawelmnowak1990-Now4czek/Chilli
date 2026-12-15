# Topic notes (the curator)

The curator groups your saves into topics and writes one short note per topic: what the saves say
together, what is still open, each point linked to its save. Your assistant reads a note with
`get_topic` instead of ten single search results, and search results name the topic a save belongs to.

You can run it by hand, or let it run by itself once a night.

## Run it every night

Add to `.env` and restart (`docker compose up -d`):

```
CURATOR_ENABLED=true
TIMEZONE=Europe/Warsaw     # your time zone, an IANA name
CURATOR_TIME=03:30         # local time of the run
```

What happens then:

- Every night at `CURATOR_TIME` (within five minutes) the service checks whether there is anything new:
  saves no grouping has seen yet, topics with new saves, or repeated search misses
  (only with `LOG_SEARCH_MISSES=true`). A night with nothing new costs nothing and leaves no trace.
- A night with work makes one run, with at most `CURATOR_MAX_TOPICS` model calls (default 10).
- The first run comes a few minutes after the restart that turned it on, if there is something to do.
- A restart or a deploy never adds a run. A server that was down at night catches up once when it
  comes back, not once for every night missed.
- A run you start by hand counts for the night, and two runs never overlap: a second one stops at once
  with a message.

## Run it by hand

```bash
docker compose exec api python -m app.curator            # preview, free: what it would do
docker compose exec api python -m app.curator --groups   # proposed topics, one model call, writes nothing
docker compose exec api python -m app.curator --apply    # assign saves and write the notes
```

On a big base the first run can take more calls than one night allows: run
`python -m app.curator --apply --max-topics 50` once, or let the nights catch up.

## Check that it works

```bash
docker compose exec api python -m app.doctor --no-llm
```

The `curator` line shows the schedule, when the last run was, its model calls and its error, if any.
Every run is a row in the `curator_runs` table:

```bash
echo "select started_at, finished_at, saves_assigned, topics_written, llm_calls, error from curator_runs order by id desc limit 10" | docker compose exec -T db psql -U chilli -d chilli
```

An old last run is fine: nights with nothing new leave no row.

## Cost

Each run makes at most `CURATOR_MAX_TOPICS` model calls: one grouping call for up to 120 saves, then
one call per topic that got new saves. On Claude Sonnet that is cents per run; on a local model it is
free. `CURATOR_MODEL` sets a cheaper model just for the curator.
The calls are also counted under `curator` in the `model calls (7 days)` line of
`python -m app.doctor`, next to the other sources ([install guide](install.md#check-the-installation)).

## Notes you edit

Assistants only read notes; they never edit them. A note you are happy with can be locked (for now with
one SQL `UPDATE topics SET locked = true WHERE name = '...'`). New saves are then only listed under it.

All settings: [configuration](configuration.md). How it was built: [docs/dev/34-curator.md](../dev/34-curator.md)
and [docs/dev/39-curator-schedule.md](../dev/39-curator-schedule.md).
