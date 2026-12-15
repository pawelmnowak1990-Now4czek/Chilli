# 41. Pinned dependencies

**Why.** `requirements.txt` listed package names without versions. A new install pulled whatever was
newest that day, so the image built a month later could run a different `mcp` or `fastapi` than the one
that passed the tests. Production on 15.12.2026 ran `mcp 2.3.0` and `fastapi 0.168.0`.

**How it works.**

- `constraints.txt` holds an exact version (`name==version`) of every package: the ones in the Docker
  image (a `pip freeze` from the production container, 0.3.0) and the test tools.
- `requirements.txt` and `requirements-dev.txt` stay readable lists of what Chilli uses and why. Their
  first line, `-c constraints.txt`, makes pip and uv take the versions from the constraints file.
  Every existing install command (Dockerfile, CI, README, CONTRIBUTING, Glama) works unchanged.
- A constraint for a package that is not installed is ignored, so the list made on Linux also works on
  macOS and Windows.
- `tests/test_requirements.py` fails when a listed package has no pin, a line is not `==`, or the
  Dockerfile stops copying the file.

**Updating a version or adding a package.**

```bash
# 1. change or add the line in requirements*.txt, then remove the old pins of what you are updating
#    from constraints.txt (or all pins, to refresh everything)
# 2. resolve on Python 3.12 in a fresh venv
uv venv --python 3.12 /tmp/pin && uv pip install --python /tmp/pin/bin/python -r requirements.txt -r requirements-dev.txt
uv pip freeze --python /tmp/pin/bin/python      # copy the new versions into constraints.txt
# 3. run the tests and build the image
.venv/bin/pytest -q && docker compose build
```

**Not covered.** The base image `python:3.12-slim` still moves (Python patch releases, Debian
packages). Pinning it by digest (`python:3.12-slim@sha256:…`) is a possible next step; it then needs a
manual bump for security fixes. There are no hashes (`--require-hashes`): it would make the file much
longer, and every contributor platform would need its own hashes.
