# 34. Curator, topic notes and search misses (stage 7c)

Stage 7c of the knowledge loop ([27-knowledge-gaps.md](27-knowledge-gaps.md) has 7a and 7b). Assistants
report gaps; the curator turns many saves on one subject into a topic note that an assistant reads
instead of ten separate results, and turns repeated empty searches into gaps. Nothing runs on its own
yet: the curator is a command, and search misses are off by default. The background schedule, the
`doctor` line and a `TIMEZONE` setting are stage 7d ([39-curator-schedule.md](39-curator-schedule.md)).

## Spec

**Search misses** (`app/search_misses.py`, `LOG_SEARCH_MISSES=false`). After `search_saves`, when the
setting is on, the query is stored in `search_misses` if there was no full-text hit and no save within
`GAP_MATCH_DISTANCE` of the query (the raw `best_distance` is stored too). The result count says
nothing: the vector half of the search always returns the nearest saves. A logging failure is logged
without the query and never breaks the search. Off by default because it stores the owner's questions.

**Topic notes** (`app/topics.py`). Tables `topics` (name unique regardless of case, Markdown `note`,
`open_questions`, `locked`, `curated_at`), `topic_saves` (a save belongs to at most one topic, unique
`save_id`), `curator_runs`, `curator_offers`, plus `knowledge_gaps.client`. All additive. MCP tools
`list_topics` and `get_topic`; every save list (search, `get_save`, `list_recent`, `top_saves`,
`from_archive`, reminders) gets a `topic` field. The ZIP export has `topics.json` and
`topics/<name>.md` linking to the save notes. Assistants cannot edit notes.

**Curator** (`app/curator.py`, prompts and answer checks in `app/curator_llm.py`):

```
python -m app.curator                          # preview: no model call, writes nothing
python -m app.curator --groups                 # one grouping call, prints proposed topics, writes nothing
python -m app.curator --apply [--max-topics N] # the real run
```

One `--apply` run:

1. Search misses asked at least twice (query vectors within 0.08, the repeat distance of
   `report_gap`) become one `missing` gap with `client = 'search'`. One-off misses wait for a repeat.
2. Grouping: up to 120 saves without a topic go to the model, numbered 1..N, with the existing topic
   names. The answer is checked: unknown numbers dropped, a save goes to the first valid group only,
   a new topic needs `CURATOR_MIN_SAVES`, a "new" name equal to an existing one (any case) is an
   assignment to it, a dropped group does not use up its saves. Offered saves are stamped in
   `curator_offers`; the next run offers never-offered saves first, then the oldest offers, so saves
   that fit nowhere cannot keep the rest out of the prompt.
3. Notes: each topic that is new or got saves since its last note gets one call (most new saves
   first, newest 40 saves, titles and summaries only). Citations `[n]` become `(save <uuid>)`.
   A `locked` topic is not rewritten and costs no call: its new saves are listed at the end. Saves the
   model calls out of date become a `stale` gap with `client = 'curator'`, at most one per save
   whatever its status, so weekly rewrites do not pile up repeats. Open gaps within
   `GAP_MATCH_DISTANCE` of one of the topic's saves become `candidate` (never `closed`).
4. A `curator_runs` row: saves assigned, notes written, gaps reported and matched, model calls, errors.

`CURATOR_MAX_TOPICS` (10) caps every model call of a run, grouping included and failed calls
included, so it is the cost limit. Each note is written in its own transaction: a failed call leaves
the other notes written, the error goes into `curator_runs`, and the topic is tried again next run.

## Where this differs from the stage plan, and why

- **The model groups, not the embeddings.** The plan grouped new saves by embedding distance, with no
  model. On the 15 demo saves (`app/demo_data.py`, three themes) the local model
  (multilingual-e5-small) cannot separate them: same-theme distances 0.12-0.24, different-theme
  0.16-0.26. Average-linkage clustering merged the SQL and app-launch saves at every threshold that
  kept each theme together, for title+summary+content, title+summary, title+tags, tags only and
  query-prefixed vectors. After subtracting the mean vector the three themes did separate, but only
  at one threshold, and there the unrelated keyboard save joined the app-launch group: no stable band
  to put in a setting. So grouping is one model call
  inside the call limit, and `--groups` is the way to look at proposed topics before `--apply`.
  Two `--groups` runs can differ.
- **`topic` on every result instead of a `topics` field on `search_saves`.** `search_saves` returns a
  list; a top-level field would break it. Hence one topic per save.
- **No `topics.embedding` column.** Nothing would read it: gaps are matched against the topic's saves.
- **`knowledge_gaps.client`** was in the plan but not in 7a; added now (`''` = an assistant).
- **`locked` is set by hand** for now (`UPDATE topics SET locked = true WHERE name = ...`); there is no
  editor yet.
- **Misses become gaps only when repeated**, because `list_gaps` feeds the digests.

## Cost

Grouping 120 saves is about 3 000 input tokens; a note about 3 000 in and 1 000 out. With the default
limit of 10 calls a week that is the plan's estimate: up to about $0.16 a week on Claude Sonnet 5.5,
less on a cheaper `CURATOR_MODEL`, nothing on a local model. One run groups at most 120 saves
(one grouping call), whatever the limit, so on a big base the first runs go like this: `--apply
--max-topics 30`, repeated until the preview shows 0 saves without a topic (or only saves that fit
nowhere), checking `llm_calls` in `curator_runs` as you go.

## How to run the tests

```bash
.venv/bin/pytest -q tests/test_curator.py tests/test_topics.py tests/test_search_misses.py tests/test_mcp.py
```

The model is replaced by a fake in every test. Not checked here: how good the real model's topics and
notes are on a real base (run `--groups` first), and the miss threshold on real questions.
