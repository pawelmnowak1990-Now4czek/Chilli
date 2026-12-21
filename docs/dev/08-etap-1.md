# Stage 1 of the roadmap: tidying up after the MVP

What was built:

1. **The MCP secret in a header** (`app/mcp_auth.py`). The MCP server listens at `/mcp` and lets in requests with the
   header `Authorization: Bearer <MCP_SECRET>`. The old address `/mcp/<MCP_SECRET>` keeps working until
   `MCP_SECRET_IN_URL=false` is set in `.env`.
2. **Merging duplicates** (`app/dedupe.py`). A screenshot and a link of the same post: the screenshot gets
   `duplicate_of = <link id>` and disappears from `search_saves` and `list_recent`. `get_save` of the link shows the
   hidden screenshots (`duplicates`), and `get_save` of the screenshot its link (`duplicate_of`). Nothing is deleted.
   The rule: the same full address (not just the domain), or both saves from the same hour and a similarity of title and
   summary of at least 0.90. The thresholds were tuned on 14 saves from 19-20.11.2026: screenshot+link pairs of the same
   post 0.91-0.97, clearly different topics at most 0.865. One pair of the same long post (a later part on the
   screenshot, 0.876) will not be merged; that is a deliberate choice.
   Addresses are compared without tracking parameters (`?s=12`, `utm_*`), but with the rest (`?v=` on YouTube).
   A hidden screenshot still takes part in search: a hit in its text returns the link.
3. **A new column without manual SQL.** On startup the service runs `db/schema.sql` (everything with
   `IF NOT EXISTS`), so the `duplicate_of` column reaches the database on the server by itself.
   `tests/test_schema_upgrade.py` checks this on the schema from the MVP.
4. **Export** (`app/export.py`): a ZIP with `saves.json` (everything except the vector) and the images.
   Since 24.11.2026 also `markdown/`: every save as a Markdown note (metadata, project ratings, summary, content, page
   copy, a link to the image), and in the JSON additionally `projects`, `page_text`, `remind_at` and `rated_at`.
5. **Backup** (`deploy/backup.sh`): `pg_dump` of the database and an archive of the images to `/opt/chilli-backups`,
   copies older than 14 days are deleted, optionally sent with rsync to another server (`BACKUP_REMOTE` in `.env`).

Tests: `.venv/bin/pytest -q` → 79 passed (89 with stage 2).

## On the server (after merging to main)

```bash
cd /opt/chilli && git pull && docker compose up -d --build
docker compose exec db psql -U chilli -d chilli -c "\d saves" | grep duplicate_of
curl -s https://chilli.example.com/health; echo
```

A line with `duplicate_of | uuid` and `"db":"ok"` should appear.

### Duplicates in saves from before the change (once)

First a preview, it writes nothing:

```bash
docker compose exec api python -m app.dedupe
```

If the pairs are right, merge for real:

```bash
docker compose exec api python -m app.dedupe --apply
```

Undoing one merge: `UPDATE saves SET duplicate_of = NULL WHERE id = '<screenshot id>';`.

### Moving the claude.ai connector to the header

claude.ai → Settings → Connectors → Chilli → edit (or remove it and add it again):

- address: `https://chilli.example.com/mcp`
- header: `Authorization` = `Bearer <MCP_SECRET>` (the secret from `grep '^MCP_SECRET=' /opt/chilli/.env`)

Check it in a conversation ("Search Chilli for what I saved about Anthropic"). If the connector was removed and added
again, also check that the scheduled weekly summary still has it turned on, and wait for the next summary. Only when
both work, turn the old address off:

```bash
echo 'MCP_SECRET_IN_URL=false' >> .env && docker compose up -d
```

A test from the server through the header (the secret does not appear on the screen):

```bash
SECRET=$(grep '^MCP_SECRET=' .env | cut -d= -f2)
curl -s -H "Authorization: Bearer $SECRET" -H "Accept: application/json, text/event-stream" \
  -H "Content-Type: application/json" https://chilli.example.com/mcp \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | head -c 200; echo
```

### Export

```bash
docker compose exec -T api python -m app.export > /root/chilli-export.zip
```

### Backup

The first run by hand:

```bash
bash deploy/backup.sh
```

Every day at 3:15 (root's cron):

```bash
(crontab -l 2>/dev/null; echo '15 3 * * * cd /opt/chilli && bash deploy/backup.sh >> /var/log/chilli-backup.log 2>&1') | crontab -
```

Sending it off the server: add `BACKUP_REMOTE=<user>@<host>:<folder>` to `.env` and, if the SSH server uses another port,
`BACKUP_SSH_PORT` (e.g. 23 at some storage box providers). The server needs an SSH key accepted on the other side.

### Restoring from a backup

```bash
docker compose exec -T db pg_restore -U chilli -d chilli --clean --if-exists < /opt/chilli-backups/db-<date>.dump
docker compose exec -T api tar -C /data -xzf - < /opt/chilli-backups/images-<date>.tar.gz
```

## What the tests did not check

- Whether the connector in claude.ai sends the `Authorization` header and how it reacts to a 401. To be safe the old
  address stays on until that is confirmed.
- `deploy/backup.sh` (only `bash -n`): pg_dump, tar in the container, cron, rsync.
- `apply_schema` on a real database in Docker (the test does the same on a local Postgres 16).
- The merge thresholds were checked on 14 saves. That is too few to rule out mistakes: watch the first weeks and undo a
  wrong merge with the query above.
- A screenshot with another screenshot of the same post (without a link) is not merged; that is outside this stage.
