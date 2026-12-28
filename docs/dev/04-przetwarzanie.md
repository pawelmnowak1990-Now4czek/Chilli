# Step 4: processing screenshots

What was built:

- `app/processing.py`: after the `/capture` response the screenshot is processed in the background (the phone
  does not wait). When the service starts, it finishes any backlog (e.g. screenshots accepted during a restart).
- `app/images.py`: the permanent copy in `/data/images/<id>.webp`, longer side at most 1568 px. The original in
  `incoming/` is deleted after successful processing.
- `app/vision.py`: Claude reads the copy and returns JSON (structured outputs): `title`, `summary`, `kind`, `tags`,
  `source_app`, `url`, `content_text`.
  The model comes from `VISION_MODEL` (empty = `claude-sonnet-5-5`), the effort from `VISION_EFFORT` (default `low`).
  The server-side fallback is on: when the model refuses, the API itself retries on another model.
- `app/embeddings.py`: a vector of 384 numbers from `multilingual-e5-small` in the quantized version (fastembed,
  ONNX, no PyTorch). The model is downloaded when the Docker image is built (`Dockerfile`), not at startup.
- Links (`source_type = 'link'`) are skipped, step 5 handles them.

## Errors and retrying

When something fails (no API key, the network, a refusal by the model), the error goes to the `error` column,
`processed_at` stays empty and the original stays in `incoming/`. Such rows are not retried automatically
(so as not to pay again and again for the same screenshot). Retrying by hand after fixing the cause:

```bash
cd /opt/chilli
docker compose exec db psql -U chilli -d chilli -c "UPDATE saves SET error = NULL WHERE error IS NOT NULL AND source_type = 'screenshot'"
docker compose restart api      # on startup the service processes the backlog
```

Since 0.4.0 there is a simpler way: `retry_save` over MCP ([43-failed-saves-tools.md](43-failed-saves-tools.md)).

## Cost and memory

- Claude: a shrunk screenshot is about 1.5 thousand input tokens plus about 1 thousand tokens of answer.
  On `claude-sonnet-5-5` ($2 / $10 per million) that is an estimated 1-1.5 cents per screenshot (not measured, check
  the Anthropic console after a few days). Other options for `VISION_MODEL`: `claude-opus-5-5` ($4 / $20),
  `claude-haiku-5-5` ($0.10 / $0.50); how well they read our screenshots was not compared.
- Embeddings: on a Mac the process with the model took about 650 MB (the full version: 1.9 GB). On the server check
  `docker stats --no-stream`.

## On the server

Needs `ANTHROPIC_API_KEY` in `/opt/chilli/.env` (see `docs/dev/wdrozenie.md`).

```bash
cd /opt/chilli
git pull
docker compose up -d --build        # the first build downloads the model and takes a few minutes
docker compose logs --tail 20 api
```

Then a screenshot with the Action Button, and after ten or twenty seconds:

```bash
docker compose exec db psql -U chilli -d chilli -c "SELECT created_at, title, kind, tags, source_app, processed_at, error FROM saves ORDER BY created_at DESC LIMIT 3"
docker stats --no-stream
```

The test screenshot waiting since step 3 is processed by itself when the service starts.

## Result of the deployment (19.11.2026)

The two screenshots from step 3 were processed at startup: title, kind, tags and app were right
(`claude-sonnet-5-5`). The owner compared `content_text` with the screen: the text is right at 1568 px. Memory after
startup: api 555 MiB, db 27 MiB, about 580 MiB together, within the budget of 1-1.5 GB.

## What the tests did not check

- Whether 1568 px (`IMAGE_MAX_SIDE`) is enough to read small print: compare the `content_text` of the first saves
  with what was on the screen. The originals are deleted, so the resolution of each copy is final.
- HEIC screenshots (since 28.12.2026 Chilli reads them, see note 50): Pillow does not open them without an extra library; iPhone screenshots are PNG, so this does
  not block anything.
