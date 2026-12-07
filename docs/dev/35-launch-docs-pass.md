# 35. Launch docs pass

A pass over the install path as a first-time user would take it, before the public launch.

## What changed

- **claude.ai connector steps.** The connector form moved to Customize → Connectors → + Add → Add
  custom connector and now has a sign-in method "API key" with "Send as: Authorization: Bearer"
  ([Anthropic help](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp)).
  A collaborator's note in anthropics/claude-ai-mcp#10 (Oct 2026) describes "No sign-in" with request
  headers instead, so `mcp-clients.md`, `beginners.md`, `install-with-ai.md` and the last lines of
  `setup.sh` give both, whichever the form shows. Not checked against the live form. `mcp-clients.md`
  also says that Claude connects from Anthropic's servers on port 443 only.
- **README.** A "Topic notes (the curator)" section, plus a line in "Why Chilli" and in "Features".
- **install.md.** The setup table has the local port question; the maintenance table has `app.curator`.
- **Ollama on Linux.** The README model table and the setup.sh note point to the `extra_hosts` line in
  `configuration.md`; before, the README listed `host.docker.internal` with no caveat.

## How it was checked

- A fresh `git clone` from GitHub, then `./setup.sh --non-interactive --no-start` with throwaway
  answers: `.env` written with mode 600, all printed values and pointers present. The containers were
  not started here (no Docker on the dev machine); the CI `image` job starts them on every PR.
- `.venv/bin/pytest -q` (the docs tests check links and anchors).
