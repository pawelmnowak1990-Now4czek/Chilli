# 44. API docs off in production

**Why.** FastAPI serves `/docs`, `/redoc` and `/openapi.json` by default, without a token. On a public
server they showed anyone every address of the API, its fields and the exact Chilli version
(`FastAPI(version=__version__)`). The owner never needs them there; a contributor on a laptop does.

**How it works.**

- New setting `API_DOCS` in `app/config.py`. Empty (the default) = automatic: off when `ENV` is
  `production` or `prod` (case and spaces ignored), on otherwise. `true` or `false` forces it. Any
  other value stops the service at startup with a message.
- `app/main.py` passes `docs_url`, `redoc_url` and `openapi_url` as `None` when the docs are off, so
  FastAPI does not create those addresses and they answer 404. `/health`, `/capture` and `/mcp` are
  unchanged.
- `setup.sh` already writes `ENV=production`, so every install made with it loses the docs on the next
  `docker compose up -d` with no change to `.env`. The code default stays `ENV=dev` (and
  `.env.example` ships `ENV=dev`), so a laptop and the tests keep the docs.
- To look at the docs on a production server for a moment: `API_DOCS=true` in `.env`, then
  `docker compose up -d`; set it back afterwards.

**Docs.** `.env.example` (commented, empty default) and `docs/guides/configuration.md` (`ENV` and
`API_DOCS` rows).

**Tests.** `tests/test_api_docs.py`: production and prod give 404 on all three addresses while `/health`
stays 200; dev gives 200; `API_DOCS=true` overrides production and `false` overrides dev; an unknown
value is refused. The app is re-imported per case, because the addresses are fixed when it is created.
`tests/test_setup_script.py` checks that the `.env` written by setup.sh turns the docs off.

```bash
.venv/bin/pytest -q tests/test_api_docs.py tests/test_setup_script.py
```
