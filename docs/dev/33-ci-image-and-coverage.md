# 33. CI: Docker image build, smoke test and a coverage floor

What: every push and pull request now also builds the Docker image and starts it, and the test job
fails when coverage of `app/` drops under 94%. The README shows the CI badge.

`.github/workflows/ci.yml` has three jobs:

- `tests`: pytest as before, now with `--cov=app --cov-fail-under=94` (`pytest-cov` is in
  `requirements-dev.txt`). Coverage was 91% before this change and 96% after it (measured on macOS; Linux may differ by a fraction); the floor sits a little
  under the measured number so a normal change does not go red, but dropping the tests of a whole module does.
- `image` (new): builds the image with buildx (`push: false`, layer cache in GitHub Actions, so the
  embedding model is not downloaded again on every run), then starts it with the real `docker-compose.yml`
  and throwaway secrets in a generated `.env`. The smoke test waits for `/health` to report `"db":"ok"`,
  posts a text save to `/capture` (expects 202) and checks that one row landed in `saves`. No model key is
  set, so processing of that save fails in the background, which this check does not care about.
  Publishing the image stays in `release.yml` on a version tag.
- `secrets`: gitleaks as before.

New tests (23): `tests/test_cli_tools.py` covers the maintenance commands `app.rerate`, `app.reprocess`,
`app.refetch` and `app.dedupe` (preview writes nothing, `--apply` writes, one failing save does not stop
the rest); `tests/test_mcp.py` adds `get_save`, `list_recent`, `set_status`, `add_feed` and
`save_feed_entry`; `tests/test_feeds.py` adds the background poller and download errors;
`tests/test_workflows.py` checks that the image job and the coverage floor stay in `ci.yml`.

Run locally:

    .venv/bin/pytest -q --cov=app --cov-report=term-missing:skip-covered

The image job needs Docker, which the build machine does not have: the smoke test was written against the
CI runner and is verified by the first CI run of the pull request that adds it.
