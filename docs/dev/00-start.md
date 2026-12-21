# Step 0: skeleton

What is there: the repository layout, the database schema, docker compose with Postgres and pgvector, a
FastAPI service with `/health`.

## State of the server (checked 19.11.2026)

- 3.7 GB RAM (2.5 GB available), 2 vCPU, 23 GB of free disk, no swap.
- nginx 1.24 on the host holds ports 80 and 443 and already serves other sites.
- certbot is installed and looks after the certificate of another site on this server.
- The system reports "System restart required".

## To do on the server before step 1

- [ ] Restart the VPS at a moment when nothing else on it is working.
- [ ] Add 2 GB of swap.
- [ ] A DNS record of type A: `chilli` → the VPS address.
- [ ] An nginx file for `chilli.example.com` (proxy to `127.0.0.1:8000`, a larger `client_max_body_size`,
      no logging of `/mcp`) and a certificate from certbot.
- [ ] The Claude API key in `.env` on the server.

Checked and closed: ports 80 and 443 (nginx on the host, Chilli joins as one more site).
