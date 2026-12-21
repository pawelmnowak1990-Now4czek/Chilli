# Step 2: POST /capture

What was built:

- `app/capture.py`: the endpoint `POST /capture`. Two request shapes under one address:
  - a multipart form with an `image` field (a screenshot) -> a row with `source_type = 'screenshot'`,
  - JSON `{"url": "https://..."}` (a link from the share sheet) -> `source_type = 'link'`.
- `app/auth.py`: a token in the header `Authorization: Bearer <CAPTURE_TOKEN>`, compared in constant time.
  An empty `CAPTURE_TOKEN` in `.env` = the service rejects everything (503) instead of letting everyone in.
- `app/storage.py`: the image lands in `/data/images/incoming/<id>.<extension>` (the `images` volume).
  The file name is the row id; the name given by the client never reaches the disk.
- `app/saves.py`: an explicit `INSERT` into `saves`.
- New setting `MAX_UPLOAD_MB` (default 15). nginx lets through up to 25 MB.

The answer comes at once: `202 {"id": "...", "status": "przyjęty"}` ("accepted"; the word is `accepted`
since version 0.1). Nothing is analysed yet, the row has `processed_at = NULL`. Reading the content with
Claude and shrinking the image (with the original deleted from `incoming/`) is step 4.

Error codes: 401 missing or wrong token, 413 image too large, 415 not an image or a wrong content type,
422 missing `image`/`url` field or an invalid address, 503 no token in the configuration.

## On the server

After updating the code (`git pull && docker compose up -d --build`):

```bash
cd /opt/chilli
TOKEN=$(grep '^CAPTURE_TOKEN=' .env | cut -d= -f2)

# a link
curl -s -X POST https://chilli.example.com/capture \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"url": "https://example.com"}'

# an image (any PNG from the server, or one uploaded with scp)
curl -s -X POST https://chilli.example.com/capture \
  -H "Authorization: Bearer $TOKEN" -F "image=@/path/to/screenshot.png"

# without a token it should be 401
curl -s -o /dev/null -w '%{http_code}\n' -X POST https://chilli.example.com/capture \
  -H "Content-Type: application/json" -d '{"url": "https://example.com"}'

# what is in the database
docker compose exec db psql -U chilli -d chilli \
  -c "SELECT id, created_at, source_type, url, image_path, processed_at FROM saves ORDER BY created_at DESC LIMIT 5"
```

The token is read from `.env` into a variable, so that it is not typed by hand or left in the shell history.
After the tests you can delete the test rows: `DELETE FROM saves WHERE url = 'https://example.com/';`
(with a slash at the end: the address validation adds it to a bare domain).
Files in `incoming/` left by test images are removed by hand: `docker compose exec api ls /data/images/incoming`.

## What the tests did not check

- A real Shortcut on an iPhone (step 3): which `Content-Type` exactly it sends for a screenshot.
  The service also recognises PNG and JPEG by their bytes, in case the Shortcut sends the generic
  `application/octet-stream`.
- Running behind nginx and in Docker (the Mac has neither).
