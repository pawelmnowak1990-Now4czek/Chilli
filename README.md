<p align="center"><img src="docs/assets/logo.svg" width="120" alt="Chilli logo: a smiling chili pepper"></p>

# Chilli

**Press the Action Button. Your AI remembers it.**

[![CI](https://github.com/pawelmnowak1990-Now4czek/Chilli/actions/workflows/ci.yml/badge.svg)](https://github.com/pawelmnowak1990-Now4czek/Chilli/actions/workflows/ci.yml)
[![Chilli MCP server – quality and maintenance score on Glama](https://glama.ai/mcp/servers/pawelmnowak1990-Now4czek/chilli/badges/score.svg)](https://glama.ai/mcp/servers/pawelmnowak1990-Now4czek/chilli)

Self-hosted memory for Claude and other MCP clients such as Cursor: screenshots and links go to your own
server, a model describes them, and your assistant finds them over MCP. ChatGPT: planned (it needs OAuth,
which Chilli does not have yet).

![Chilli demo: save a screenshot or a link with one tap, then ask your AI about it weeks later](docs/assets/demo.gif)

<sub>An illustration of the flow, not a screen recording; the chat answers are what Chilli returns for its demo data. [Full video (MP4)](docs/assets/demo.mp4).</sub>

> **New to servers? You do not need to be technical.**
> [Step-by-step install guide](docs/guides/beginners.md): rent a small server, point a domain at it,
> run one installer, add the phone button (iPhone or Android) and connect your AI app, in about an hour.
> Or [let an AI assistant guide you](docs/guides/install-with-ai.md): paste one prompt into Claude,
> ChatGPT or Gemini and it walks you through every step.

## Why Chilli

- **One-button capture.** Works with any phone. On iPhone the Action Button saves a screenshot; on
  Android you share it from the screenshot preview; the share sheet saves a link on both. A browser extension saves pages, selections and tab screenshots. No folders, tags or titles.
- **A remote MCP server.** Add it as a custom connector in claude.ai and your saves are there in every
  chat and in scheduled tasks, not only on one computer.
- **Ratings per project.** Describe your projects once; every save gets a 1-10 usefulness score for each.
- **Recall.** Forgotten but useful saves come back (`from_archive`), reminders when you ask for them,
  and a daily or weekly digest written by a scheduled task.
- **Knowledge gaps.** When your assistant looks for something and Chilli has nothing, it reports the
  gap (`report_gap`); the next save that answers it is pointed out in your digest.
- **Topic notes.** A curator groups your saves into topics and writes one short note per topic: what
  the saves say together, with links back to each save. See [Topic notes](#topic-notes-the-curator).
- **Your X bookmarks, automatically (optional).** Connect your X account once and every post you bookmark
  on X becomes a save, through the official X API and your own developer app (typically under $1 a month).
- **Bring your own model.** Anthropic, or any OpenAI-compatible API, including a local model in Ollama.
- **Small to run.** One `docker compose` with Postgres on a small VPS or a home server.

## Quick start

1. `git clone https://github.com/pawelmnowak1990-Now4czek/chilli.git && cd chilli`
2. `./setup.sh` asks for your domain, model and key, writes `.env`, starts the containers and prints
   your capture token and MCP address.
3. Add the [iPhone Shortcut](docs/guides/ios-shortcuts.md) or the [Android share shortcuts](docs/guides/android.md), and the [connector in your AI client](docs/guides/mcp-clients.md).
4. Optional: the [browser extension](docs/guides/browser-extension.md) for Chrome, Edge, Brave, Arc and
   Dia: install it from the [Chrome Web Store](https://chromewebstore.google.com/detail/bgbegcaahiakhkhlcnhnknpfmamghonp).

Details, nginx instead of Caddy, updates and backups: [docs/guides/install.md](docs/guides/install.md).
Never rented a server? [Step-by-step guide for non-technical people](docs/guides/beginners.md), or
[let an AI assistant guide you](docs/guides/install-with-ai.md) with a ready-to-paste prompt.
Try it with demo data first: `docker compose exec api python -m app.demo_seed --apply`
([more](docs/guides/install.md#try-it-with-demo-data)).

## Privacy

- Your saves, screenshots and ratings live only on your server, in your database.
- Screenshots and page text are sent to the model provider you configure, to be described; with a
  local model (Ollama, LM Studio) they never leave your machines.
- Embeddings are computed locally; search needs no API.
- To read a saved link, the server fetches that page from its site; posts on X go through the public
  fxtwitter API.
- With the X bookmarks import on, Chilli reads only your bookmarks, using your own X app's keys; the X
  access tokens stay in your database and are never logged.
- No telemetry: nothing is sent to the authors.

## Status

v0.4, early. Tested live with Claude (Anthropic) and once with a local model in Ollama; the other
OpenAI-compatible services are covered by tests only so far. ChatGPT is not supported yet: its connectors may require OAuth, which is
planned ([details](docs/guides/mcp-clients.md#chatgpt)). Feedback and reports of what works are welcome via
[issues](https://github.com/pawelmnowak1990-Now4czek/chilli/issues).

License: MIT, see [LICENSE](LICENSE).

## Features

- Screenshots (iPhone Action Button or Back Tap, Android share sheet), links (share sheet on iPhone and Android), selected text, page and tab
  screenshots (browser extension).
- Full text: screenshots are transcribed, linked pages are fetched (articles via trafilatura, posts on X via
  a public API), so search works on the content, not only the title.
- Hybrid search (full-text plus semantic, with a local embedding model that needs no API).
- Duplicate merging (a screenshot and a link of the same page become one finding).
- Usefulness rating per project, "from the archive" recall, reminders, RSS subscriptions rated by project.
- Topic notes written by the curator (nightly with `CURATOR_ENABLED=true`, or `python -m app.curator`), readable over MCP (`list_topics`, `get_topic`)
  and included in the export.
- X bookmarks import (optional): new bookmarks are fetched every 30 minutes and saved like a shared link;
  OAuth 2.0 with your own X app, off unless configured. Guide: [docs/guides/x-bookmarks.md](docs/guides/x-bookmarks.md).
- "You already have something on this": the browser extension shows related saves for the page you are on.
- Markdown and JSON export (`python -m app.export`), daily backups (`deploy/backup.sh`).
- Any model: Claude, or any OpenAI-compatible API (OpenAI, OpenRouter, Gemini, Ollama, LM Studio, vLLM).
- Descriptions in your language (`CONTENT_LANGUAGE`); transcribed text stays in its original language.

## Topic notes (the curator)

Single saves are easy to find but hard to see together. The curator reads the saves that have no topic
yet, groups them (one model call for up to 120 saves), and writes a note for each topic: what the saves
say together and what is still open, each point linked to its save. Saves that look out of date or
contradict another one are reported as knowledge gaps. Search results then name their topic, and your
assistant can read the whole note with `get_topic`.

Set `CURATOR_ENABLED=true` and it runs by itself once a night at `CURATOR_TIME` (default 03:30) in
your `TIMEZONE`. Nights with nothing new cost nothing, and restarts never add a run. It is off by
default, because every run calls the model on your key. You can also run it by hand:

```bash
docker compose exec api python -m app.curator            # preview, free: what it would do
docker compose exec api python -m app.curator --groups   # proposed topics, one model call, writes nothing
docker compose exec api python -m app.curator --apply    # assign saves and write the notes
```

Every model call in a run counts against `CURATOR_MAX_TOPICS` (default 10), so a run costs cents on
Claude Sonnet and nothing on a local model. Assistants only read notes; they never edit them. A note
you are happy with can be locked (for now with one SQL `UPDATE`), and new saves are then only listed under it.
Guide: [docs/guides/curator.md](docs/guides/curator.md).

## Requirements

- A Linux server or a home machine with Docker and the Docker Compose plugin.
- About 1-1.5 GB of free RAM for Chilli (Postgres with pgvector plus the service with the local
  embedding model), 2 vCPU, a few GB of disk. On a 2 GB machine, add swap (see the install guide).
- For use from the phone: a domain (or subdomain) with a DNS A record pointing at the server, so
  Chilli can be reached over HTTPS. Without one, Chilli runs local-only.
- A model: an API key for Claude or an OpenAI-compatible service, or a local server such as Ollama
  with a model that can read images.

## How it works

```
iPhone Shortcut / Android share / browser extension
        |  HTTPS, Authorization: Bearer <CAPTURE_TOKEN>
        v
   POST /capture  --->  answers at once, processing runs in the background:
                          screenshot -> model reads it (title, summary, kind, tags, full text)
                          link       -> page fetched -> model describes it
                          then: local embedding -> Postgres + pgvector -> rating per project
        ^
        |  MCP (Streamable HTTP), Authorization: Bearer <MCP_SECRET>
AI clients: claude.ai, Claude Code, Cursor, ...   tools: search_saves, top_saves, from_archive, report_gap, ...
```

One service and one database in Docker Compose. The phone holds no logic: the shortcuts (iPhone or Android) only send
the screenshot or the link.

## Model providers

| Provider | `LLM_PROVIDER` | `LLM_BASE_URL` | Tested live |
| --- | --- | --- | --- |
| Claude (Anthropic) | `anthropic` | empty | yes (claude-sonnet-5-5) |
| OpenAI | `openai` | empty | not yet |
| OpenRouter | `openai` | `https://openrouter.ai/api/v1` | not yet |
| Gemini (OpenAI-compatible endpoint) | `openai` | `https://generativelanguage.googleapis.com/v1beta/openai/` | not yet |
| Ollama | `openai` | `http://host.docker.internal:11434/v1` | once, `qwen2.5vl:7b`, without Docker ([notes](docs/dev/31-local-model-test.md)) |
| LM Studio | `openai` | `http://host.docker.internal:1234/v1` | not yet |
| vLLM | `openai` | your server's `/v1` address | not yet |

The OpenAI-compatible adapter is covered by tests against a simulated server; real servers differ in
structured-output support, and small local models read fine print on screenshots less reliably.
On Linux, `host.docker.internal` (Ollama, LM Studio on the same machine) needs one `extra_hosts` line in
`docker-compose.yml`, see [configuration](docs/guides/configuration.md#model).
Reports of what works are welcome. Details: [docs/guides/configuration.md](docs/guides/configuration.md).

## Guides

- [Install without being technical: server, domain, phone, AI app](docs/guides/beginners.md)
- [Install with an AI assistant (ready-to-paste prompt)](docs/guides/install-with-ai.md)
- [Install, update, back up](docs/guides/install.md)
- [Configuration: every `.env` variable](docs/guides/configuration.md)
- [iPhone Shortcuts](docs/guides/ios-shortcuts.md)
- [Android (HTTP Shortcuts)](docs/guides/android.md)
- [Browser extension](docs/guides/browser-extension.md)
- [AI clients over MCP](docs/guides/mcp-clients.md)
- [Daily and weekly digests](docs/guides/digests.md)
- [Topic notes: the nightly curator](docs/guides/curator.md)
- [X bookmarks import (optional)](docs/guides/x-bookmarks.md)
- [Build log (developer notes)](docs/dev/README.md)

## Development

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt -r requirements-dev.txt
.venv/bin/pytest -q
```

The tests start a temporary Postgres 16 with pgvector through the `pgserver` package, so they need no Docker.

## Author

Created by [Paweł Nowak](https://github.com/pawelmnowak1990-Now4czek) ([@Nowak1990P](https://x.com/Nowak1990P) on X).

## License

MIT, see [LICENSE](LICENSE).
