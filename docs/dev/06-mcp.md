# Step 6: the MCP server

> The secret in the address, described here, is the old way. Today clients send it in a header:
> [mcp-clients.md](../guides/mcp-clients.md).

What was built:

- `app/mcp_server.py`: an MCP server (SDK `mcp` 2.x, Streamable HTTP transport, no sessions) at
  `https://chilli.example.com/mcp/<MCP_SECRET>`. Without `MCP_SECRET` in `.env` the MCP server is not exposed at all.
- Tools:
  - `search_saves(query, limit, status)`: hybrid search (full-text + by meaning, Reciprocal Rank Fusion),
  - `get_save(save_id)`: the full save with the whole text,
  - `list_recent(days, status, limit)`: the latest saves (for the weekly summary),
  - `set_status(save_id, status, note)`: `nowy` / `przejrzany` / `wykorzystany` / `archiwum` + a note.
- `app/search.py`: the explicit SQL of these queries.
- The secret stays out of the logs: nginx has `access_log off` for `/mcp`, and uvicorn logs `/mcp/***` (a filter in
  `app/main.py`).
- Protection against DNS rebinding: the MCP server answers only to the Host header `chilli.example.com` (and localhost).

Checked locally on 20.11.2026: initialize, `list_recent`, `search_saves` with the real embedding model, 404 for a wrong
secret, no secret in the log.

## On the server

```bash
cd /opt/chilli && git pull && docker compose up -d --build
SECRET=$(grep '^MCP_SECRET=' .env | cut -d= -f2)
curl -s -H "Accept: application/json, text/event-stream" -H "Content-Type: application/json" \
  "https://chilli.example.com/mcp/$SECRET" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"list_recent","arguments":{"days":3}}}' | head -c 300; echo
docker compose logs --tail 5 api     # the log should show /mcp/***, not the secret
```

## Connecting it in Claude

claude.ai → Settings → Connectors → Add custom connector:
- name: `Chilli`
- address: `https://chilli.example.com/mcp/<MCP_SECRET>` (the secret from `grep '^MCP_SECRET=' /opt/chilli/.env`)
- without OAuth (the secret address is the whole access; do not share it with anyone).

A test in a conversation: "Search Chilli for what I saved about Anthropic".

## What the tests did not check

- The connection of Claude itself (the connector) with the server through nginx and HTTPS.
- The quality of the search on a larger number of saves (only a few so far).

Deployed 20.11.2026: the test over HTTPS from the server is fine, the "Chilli" connector (No sign-in) was added in
claude.ai and works in a conversation.
