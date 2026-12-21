# Step 3: the "Chilli: screenshot" Shortcut on the Action Button

The phone has no logic: the Shortcut takes a screenshot, sends it to `/capture` and shows the result.
Nothing changes on the server, the endpoint has been ready since step 2.
The current guide: [ios-shortcuts.md](../guides/ios-shortcuts.md).

## Building the Shortcut (the Shortcuts app on the iPhone)

1. New shortcut (+), name: **Chilli: screenshot**.
2. Action **Take Screenshot**.
3. Action **Get Contents of URL**:
   - URL: `https://chilli.example.com/capture`
   - expand "Show More" with the arrow:
   - Method: **POST**
   - Headers: add a header, key `Authorization`, value `Bearer ` + the token
     (the word Bearer, a space, then `CAPTURE_TOKEN` from the password manager; no quotes).
   - Request Body: **Form**. Add a field of type **File**, key `image`,
     value: the **Screenshot** variable (the result of the action in point 2).
4. Action **If**: input = **Contents of URL**, condition **contains**, text `przyjęty`
   (the success word at that time; `accepted` since version 0.1).
   - in the If branch: **Show Notification**, text `Saved to Chilli`.
   - in the Otherwise branch: **Show Alert** with **Contents of URL**
     (you see the server's message, e.g. `missing token` or `wrong token`).

Shortcuts do not stop on an HTTP error code, they only return the body of the answer. That is why we look
for the success word in the answer `202 {"id": "...", "status": "przyjęty"}`.

## Putting it on a button

- iPhone with an Action Button: Settings → Action Button → swipe to **Shortcut** → choose **Chilli: screenshot**.
- Without one: Settings → Accessibility → Touch → Back Tap → Double Tap → **Chilli: screenshot**.

On the first run iOS asks whether the Shortcut may connect to `chilli.example.com`. Choose **Always Allow**,
otherwise the question comes back with every save.

## Security

The token is written into the Shortcut for good. Do not share this Shortcut with anyone (an exported Shortcut
contains the token). If it leaks: a new `openssl rand -hex 32` in `.env` on the server, `docker compose up -d`,
the new token in the Shortcut.

## Checking on the server

```bash
cd /opt/chilli
docker compose exec db psql -U chilli -d chilli \
  -c "SELECT id, created_at, source_type, image_path, processed_at FROM saves ORDER BY created_at DESC LIMIT 5"
docker compose exec api ls -la /data/images/incoming
```

There should be a `screenshot` row and a file `<id>.png` of a few MB.

If something fails, the service logs (without the token, uvicorn logs only the path and the code):

```bash
docker compose logs --tail 20 api
```

## Pitfalls from the first test (19.11.2026)

- **400 Bad Request from nginx** (a page with the nginx name, in access.log `"POST /capture HTTP/1.1" 400 166`):
  an invisible character (a line break) in the header value after pasting the token from a terminal. The cure:
  delete the header and add it again, type the key by hand, paste the token and check its end with backspace.
  Get the token with `grep '^CAPTURE_TOKEN=' /opt/chilli/.env | cut -d= -f2`.
- **"Cannot convert from Dictionary to URL"** in the If action: the server answered correctly (JSON), but the
  Contents of URL variable had the wrong type set. Tap the variable in If → Type → **Text**.
- When choosing the variable for the `image` field only Clipboard, Current Date and so on are offered: the
  "Take Screenshot" block is missing above "Get Contents of URL". Do not use "Shortcut Input", with the Action
  Button it is empty.
- The condition in If must be **contains**, not "is".

The first screenshot from an iPhone arrived on 19.11.2026 at 21:03 UTC as `image/png` (a `screenshot` row).

## What was not known before the test

- Which `Content-Type` Shortcuts give the screenshot file. The service accepts `image/png`, `image/jpeg`,
  `image/heic`, and for the generic `application/octet-stream` it recognises PNG and JPEG by their bytes. If a 415
  comes out anyway, the alert says that this is not a supported image, and support can be added.
- How long sending a screenshot over a mobile network takes (usually 2-6 MB).
