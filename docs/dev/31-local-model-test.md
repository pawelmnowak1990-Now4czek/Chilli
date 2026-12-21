# 31. First run on a local model (Ollama)

Question to answer: does the processing, rating included, work on a local model without an API key?
Tested on a Mac mini (16 GB RAM) with Ollama 0.40.18 and `qwen2.5vl:7b`, Chilli run from the repo
without Docker (Postgres through `pgserver`).

## What broke on main

- Screenshots worked: title, summary, tags and full text were right, and Ollama accepts the WebP copy.
- Rating failed silently. With `response_format: json_schema` the model answered `{"matches": []}` in
  about a second, so `rated_at` was set and no error was stored: the save looked like it fit no project.
- A link failed with `the answer was cut off at the token limit`: the model repeated tags until the limit.

Likely cause (from an A/B on the same page, not from Ollama's code): Ollama enforces json_schema as a
grammar only, so the model sees the JSON shape but not the field descriptions. The same request with
the schema in the system prompt answered in 13 s with correct JSON; without it, 79 s and cut off.

## The fix

`app/llm/openai_provider.py` writes the schema into the system prompt in json_schema mode too.
On paid OpenAI-compatible APIs this costs a few hundred prompt tokens per call. The Claude path is unchanged.

Results after the fix (one run each, screenshots generated with clean text):

| Save | Kind | Rating |
| --- | --- | --- |
| screenshot, dragging cards in a game engine | pomysł | a game project 9 |
| screenshot, incremental loading (described on main, only rated again) | inne | a data project 9 |
| modern-sql.com, FILTER clause | artykuł | a data project 7 |
| Wikipedia, ETL (27k characters) | artykuł | a data project 7 |

Times: 20-60 s per call. The Polish output has small mistakes.

## Long pages need a larger context

Ollama's default context is 4096 tokens, and a longer prompt is cut from the start without an error
(`truncating input prompt` in the Ollama log). The system prompt goes first, so the language
instruction is lost: the ETL page came back in English and as `produkt`. With
`OLLAMA_CONTEXT_LENGTH=16384` it came back in Polish as `artykuł`. Ollama's OpenAI endpoint ignores a
context size sent in the request, so this is set where Ollama runs (noted in `.env.example`).
On 16 GB RAM the 7B model with that context pushes the Mac into about 5 GB of swap.

## How to run it

```
OLLAMA_CONTEXT_LENGTH=16384 ollama serve
ollama pull qwen2.5vl:7b
# .env: LLM_PROVIDER=openai, LLM_MODEL=qwen2.5vl:7b, LLM_API_KEY empty,
#       LLM_BASE_URL=http://localhost:11434/v1 (http://host.docker.internal:11434/v1 from docker compose)
```

Old saves rated on main before this fix have `rated_at` set and no ratings; `python -m app.rerate --all --apply`
rates them again.
