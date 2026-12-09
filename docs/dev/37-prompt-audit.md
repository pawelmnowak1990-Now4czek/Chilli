# 37. Prompt audit against harness anti-patterns

Every prompt, tool description and digest template was checked against Anthropic's article
"Unhobbling agent harnesses" (https://claude.dev/blog/unhobbling-agent-harnesses/), with the
`/claude-api prompt-audit` and `harness-audit` method. Target models: Claude Sonnet 5.5 at effort
`low` (the default) and a small local model (qwen2.5vl:7b on Ollama).

Result: the prompts had none of the main anti-patterns. There were no boosters (IMPORTANT, MUST),
no verification rituals, no "think step by step" and no forced sub-agents. The prompts for
screenshots, links, project ratings and the prompt-injection guard stay as they are: they give
reasons, not steps, and the small model needs their field rules
([31-local-model-test.md](31-local-model-test.md)).

## What changed

- `set_status` description (`app/mcp_server.py`): a note replaces the current one. It is not
  appended, as the old text suggested. The description now also says when the reminder is cleared,
  which matches `search.set_status`.
- `list_recent` description: its parameters, the limit of 100, and that hidden duplicates are left out.
- `search_saves`: "in Polish or English" is replaced with how the language of the query works. Full
  text uses the `simple` configuration, and the embeddings are multilingual.
- Curator note (`app/curator_llm.py`): "at most about 200 words" became "short enough to read in a
  minute". The hard limit stays in code (`MAX_NOTE_CHARS`). Not tested on a local model.
- Digest templates (`docs/guides/digests.md`): the numbered steps became a list of the data and the
  goal, and a rule was added: a tool error is reported in the message, not hidden as "nothing new".

## How to check

`.venv/bin/pytest -q` (all green).

## Curator note, measured before and after

20 real topics (3-9 saves each) exported from the server. Each topic note was written from scratch
(no current note) with Claude Sonnet 5.5 at effort `low`, with the old and the new prompt, twice
each: 80 calls, same request as `curator_llm.write_note`.

| | old ("about 200 words") | new ("read in a minute") |
|---|---|---|
| note length, median (min-max), characters | 1069 (835-1477) | 1149 (777-2023) |
| words, median | 154 | 168 |
| citations per note, median | 9 | 11 |
| saves cited | all | all |
| output tokens, median | 730 | 809 |
| cost of 40 calls | $0.45 | $0.47 |

New notes are about 7% longer (per topic between 0.9x and 1.34x) and cite a little more. No note came
near `MAX_NOTE_CHARS` (6000), and the difference between two runs of one prompt was 5-6%, so the
change is small and safe. Notes the curator wrote in production with the old prompt (which also see
the current note) have a median of about 1400 characters.
