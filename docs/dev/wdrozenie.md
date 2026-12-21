# Deployment on a VPS

> A historical note from November 2026. The current instructions: [install.md](../guides/install.md).
> Today changes in `db/schema.sql` reach the database by themselves when the service starts, and the nginx file is
> made from `deploy/nginx/chilli.conf.template`.

Preparing a server once and starting Chilli for the first time. The order matters.
Other services and nginx sites on the same server are not touched.

State: the guide was written without access to the server. nginx and docker compose were not tested live (the Mac has
neither Docker nor nginx). Every step has a command that checks it; run them.

## 1. Restart the server

The system reports "System restart required". Do it when nothing else on the server is working.

```bash
docker ps                        # make sure nothing important is running right now
sudo reboot
```

After the restart `docker ps` should show that the other containers came up by themselves
(they have `restart: unless-stopped` or `always`; if not, start them as usual).

## 2. 2 GB of swap

The server has about 2.5 GB of free RAM and no swap. The embedding model in step 4 takes a lot of memory for a moment at
startup, and without swap the kernel then kills some process, possibly one of another service.

```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab     # so that the swap survives a restart
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swappiness.conf
sudo sysctl --system
```

Check: `free -h` shows `Swap: 2.0Gi`. `swappiness=10` means: use swap only when needed, do not move active database data there.

## 3. The DNS record

At the provider of the domain `example.com`: a record of type **A**, name `chilli`, value = the server's public IPv4 address.
If your other sites there also have an AAAA record, add one for `chilli` too.

Check (from any computer, it can take a few minutes):

```bash
dig +short chilli.example.com
```

## 4. The code on the server

The repository was private then, so the server needed read access. The simplest way is a read-only key (a deploy key):

```bash
ssh-keygen -t ed25519 -f ~/.ssh/chilli_deploy -N ""
cat ~/.ssh/chilli_deploy.pub
```

Paste the public key on GitHub: the repository → Settings → Deploy keys → Add deploy key (without "Allow write access").
Then:

```bash
sudo mkdir -p /opt/chilli && sudo chown "$USER" /opt/chilli
GIT_SSH_COMMAND="ssh -i ~/.ssh/chilli_deploy" git clone git@github.com:<owner>/chilli.git /opt/chilli
cd /opt/chilli
git config core.sshCommand "ssh -i ~/.ssh/chilli_deploy"      # later `git pull` uses this key
```

## 5. The .env file

```bash
cd /opt/chilli
cp .env.example .env
chmod 600 .env
openssl rand -hex 32      # the result goes to CAPTURE_TOKEN
openssl rand -hex 32      # the result goes to MCP_SECRET
openssl rand -hex 24      # the result goes to POSTGRES_PASSWORD
nano .env
```

Set `ENV=prod`. `ANTHROPIC_API_KEY` and `VISION_MODEL` are needed only from step 4 of the build log, they can stay empty for now.
Store `CAPTURE_TOKEN` in a password manager too, the iPhone Shortcut needs it.

Note: `POSTGRES_PASSWORD` is read only when the database is created. Changing it later in `.env` does not change the password in
an existing database (that takes an `ALTER USER` in psql).

## 6. Starting the containers

First check whether port 8000 is free (another service could be using it):

```bash
sudo ss -ltnp | grep ':8000' || echo "port 8000 is free"
```

```bash
cd /opt/chilli
docker compose up -d --build
docker compose ps                         # db: healthy, api: running
curl -s http://127.0.0.1:8000/health      # {"status":"ok","env":"prod","db":"ok"}
```

The project is called `chilli` (after the folder), so its containers and volumes do not collide with those of other projects.

## 7. nginx and the certificate

```bash
cd /opt/chilli
sudo cp deploy/nginx/chilli.conf /etc/nginx/sites-available/chilli
sudo ln -s /etc/nginx/sites-available/chilli /etc/nginx/sites-enabled/chilli
sudo nginx -t                    # must be "syntax is ok" and "test is successful"
sudo systemctl reload nginx
curl -s http://chilli.example.com/health
```

Only when it works over http (DNS already points at the server), the certificate:

```bash
sudo certbot --nginx -d chilli.example.com
```

Certbot adds the part with port 443 and the redirect from http to `/etc/nginx/sites-available/chilli`.
Certbot's timer renews the new certificate as well.

Check:

```bash
curl -s https://chilli.example.com/health
sudo certbot renew --dry-run
```

To do with step 6 of the build log (the MCP server), so that the secret address does not reach the logs in two places this
configuration does not catch yet:

- the `server` block on port 80 added by certbot (the redirect to https) logs requests, so opening `http://.../mcp/<secret>`
  leaves a trace; it needs `access_log off;` or its own `location /mcp`,
- uvicorn writes the path of every request to `docker compose logs api`; `/mcp` has to be cut out of its access log.

If `nginx -t` fails: `sudo rm /etc/nginx/sites-enabled/chilli && sudo systemctl reload nginx` brings back the state from before.

## Updating after changes in the code

```bash
cd /opt/chilli
git pull
docker compose up -d --build
```

## Memory use

Chilli's budget is about 1-1.5 GB. To look: `docker stats --no-stream`.
