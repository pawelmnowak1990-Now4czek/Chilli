"""End-to-end check of Chilli on this computer: the real service, a temporary database, no `.env`, no internet.

    .venv/bin/python .claude/skills/verify/verify.py            # checks this checkout
    .venv/bin/python .claude/skills/verify/verify.py --repo DIR # checks another copy (e.g. with a planted bug)
    ... --keep                                                  # keeps the temporary folder with the log

What is real: uvicorn with app.main, Postgres 16 with pgvector (pgserver), the local embedding model, HTTP
requests to /capture, /related and /mcp. What is replaced: the paid model (a small OpenAI-compatible server in
this file) and the web (two pages served from this file). The service gets an environment built here from
scratch and runs in an empty folder, so a `.env` in the repository is neither read nor needed.

Each check stands for a bug that once reached the owner or a server; SKILL.md says which. One line per check
(OK or FAIL with the evidence), exit code 1 when anything failed.
"""

import argparse
import base64
import io
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
from pathlib import Path
from typing import Any

import httpx
import pgserver
import psycopg
from PIL import Image

HERE = Path(__file__).resolve().parents[3]
PUBLIC_HOST = "chilli.example.test"
PROJECT = "Balcony garden"
ARTICLE = (
    "<html><head><title>Self-watering planters</title></head><body><nav>Menu Home Contact</nav><article>"
    "<h1>Self-watering planters</h1><p>A self-watering planter keeps tomatoes alive for two weeks of holiday, because the "
    "roots draw water from a tank under the soil through a wick, so nobody has to come by with a can.</p><p>Fill the tank "
    "to the overflow hole and cover it, otherwise mosquitoes move in within a few warm days.</p></article></body></html>"
)


class World(BaseHTTPRequestHandler):
    """The outside world on localhost: two web pages and the paid model."""

    model_calls: list[str] = []
    image_sizes: list[tuple[int, int]] = []

    def log_message(self, *args: Any) -> None:
        pass

    def _send(self, code: int, body: str, kind: str) -> None:
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path.startswith("/blocked"):
            return self._send(403, "no robots", "text/html")
        self._send(200, ARTICLE, "text/html; charset=utf-8")

    def do_POST(self) -> None:
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        schema = request["response_format"]["json_schema"]["name"]
        World.model_calls.append(schema)
        parts = request["messages"][-1]["content"]
        text = next((p["text"] for p in parts if p["type"] == "text"), "")
        for part in parts:
            if part["type"] == "image_url":
                raw = base64.b64decode(part["image_url"]["url"].split(",", 1)[1])
                World.image_sizes.append(Image.open(io.BytesIO(raw)).size)
        page_title = re.search(r"Page title: (.*)", text)
        described = {
            "title": f"Note: {page_title.group(1) if page_title else 'a photo'}", "summary": text[-300:] or "A photo.",
            "kind": "inne", "tags": ["verify"], "source_app": None, "url": None, "content_text": "Text read from the photo",
        }
        answers = {
            "LinkAnalysis": {k: v for k, v in described.items() if k not in ("url", "content_text")},
            "SaveAnalysis": described,
            "RelevanceRating": {"matches": [{"project": PROJECT, "score": 8, "reason": "Fits."}]},
        }
        message = {"role": "assistant", "content": json.dumps(answers[schema])}
        self._send(200, json.dumps({
            "id": "x", "object": "chat.completion", "created": 0, "model": "fake",
            "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
        }), "application/json")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def model_cache(repo: Path) -> Path:
    """The embedding model the tests already downloaded: in this checkout, or in the main one (worktrees)."""
    common = subprocess.run(["git", "-C", str(HERE), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True).stdout.strip()
    for base in (repo, HERE, Path(common).parent if common else HERE):
        if (base / ".cache" / "models").is_dir():
            return base / ".cache" / "models"
    return repo / ".cache" / "models"  # downloaded on first use (about 120 MB)


class Chilli:
    """The service as a separate process, started the way the Docker image starts it."""

    def __init__(self, repo: Path, work: Path, world_port: int, database_url: str) -> None:
        self.repo, self.work, self.port = repo, work, free_port()
        self.token, self.mcp_secret = secrets.token_hex(32), secrets.token_hex(32)
        self.log_path = work / "service.log"
        self.env = {
            "PATH": os.environ["PATH"], "HOME": str(work), "PYTHONPATH": str(repo), "PYTHONDONTWRITEBYTECODE": "1",
            "ENV": "production", "PUBLIC_URL": f"https://{PUBLIC_HOST}", "DATABASE_URL": database_url,
            "CAPTURE_TOKEN": self.token, "MCP_SECRET": self.mcp_secret, "MCP_SECRET_IN_URL": "false",
            "LLM_PROVIDER": "openai", "LLM_MODEL": "fake", "LLM_API_KEY": "verify-key",
            "LLM_BASE_URL": f"http://127.0.0.1:{world_port}/v1", "FETCH_PRIVATE_ADDRESSES": "true",
            "FEED_POLL_HOURS": "0", "IMAGES_DIR": str(work / "images"), "EMBEDDING_CACHE_DIR": str(model_cache(repo)),
        }
        self.http = httpx.Client(base_url=f"http://127.0.0.1:{self.port}", timeout=30)
        self.process: subprocess.Popen[bytes] | None = None

    def run_module(self, *args: str) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run([sys.executable, "-m", *args], cwd=self.work, env=self.env, capture_output=True, timeout=120)

    def start(self) -> None:
        self.process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(self.port)],
            cwd=self.work, env=self.env, stdout=self.log_path.open("ab"), stderr=subprocess.STDOUT,
        )
        for _ in range(120):
            if self.process.poll() is not None:
                break
            try:
                if self.http.get("/health").json()["db"] == "ok":
                    return
            except (httpx.HTTPError, ValueError, KeyError):
                pass
            time.sleep(0.25)
        raise RuntimeError("the service did not start:\n" + self.log()[-2000:])

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(20)
            except subprocess.TimeoutExpired:
                self.process.kill()

    def log(self) -> str:
        return self.log_path.read_text(errors="replace") if self.log_path.exists() else ""

    def capture(self, **kwargs: Any) -> httpx.Response:
        # A lowercase scheme and a stray space: what a token pasted on a phone looks like.
        return self.http.post("/capture", headers={"Authorization": f"bearer  {self.token}"}, **kwargs)

    def rpc(self, method: str, params: dict[str, Any], secret: str | None = None, host: str = PUBLIC_HOST) -> httpx.Response:
        headers = {"Authorization": f"Bearer {secret or self.mcp_secret}", "Host": host,
                   "Accept": "application/json, text/event-stream", "User-Agent": "verify/1"}
        return self.http.post("/mcp", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})

    def tool(self, name: str, /, **arguments: Any) -> Any:
        """What the assistant gets: the structured result, or the error text."""
        result = self.rpc("tools/call", {"name": name, "arguments": arguments}).json()["result"]
        if result.get("isError"):
            return result["content"][0]["text"]
        data = result["structuredContent"]
        return data["result"] if set(data) == {"result"} else data


class Checks:
    def __init__(self) -> None:
        self.failed = 0

    def __call__(self, name: str, check: Callable[[], tuple[bool, Any]]) -> None:
        """Runs one check. An exception is a failure too, so one broken step does not hide the others."""
        try:
            ok, evidence = check()
        except Exception as error:  # noqa: BLE001
            ok, evidence = False, f"{type(error).__name__}: {error}"
        self.failed += not ok
        print(f"{'OK  ' if ok else 'FAIL'}  {name}: {str(evidence)[:300]}", flush=True)


def verify(app: Chilli, db: psycopg.Connection, web: str, check: Checks) -> None:
    def row(save_id: str, columns: str = "title, error, processed_at IS NOT NULL") -> tuple[Any, ...]:
        found = db.execute(f"SELECT {columns} FROM saves WHERE id = %s", (save_id,)).fetchone()
        return found or ()

    def wait_done(save_id: str) -> tuple[Any, ...]:
        """202 only means "accepted". Done = processed and rated, or an error in the row."""
        for _ in range(160):
            state = row(save_id, "title, error, processed_at IS NOT NULL, rated_at IS NOT NULL")
            if state and (state[1] or (state[2] and state[3])):
                return state
            time.sleep(0.25)
        raise TimeoutError(f"not processed: {row(save_id)}")

    def saved(response: httpx.Response) -> str:
        assert response.status_code == 202, f"{response.status_code} {response.text}"
        return response.json()["id"]

    check("upgrade of an old database", lambda: (
        db.execute("SELECT title FROM saves").fetchall() == [("old row",)]
        and db.execute("SELECT to_regclass('topics') IS NOT NULL").fetchone()[0], "old row kept, new tables there"))
    check("API docs closed in production", lambda: (
        [app.http.get(p).status_code for p in ("/docs", "/openapi.json")] == [404, 404], "404, 404"))
    check("MCP answers for PUBLIC_URL only, with the secret only", lambda: (
        (codes := [app.rpc("tools/list", {}).status_code, app.rpc("tools/list", {}, secret="wrong").status_code,
                   app.rpc("tools/list", {}, host="evil.example").status_code]) == [200, 401, 421], codes))
    check("project added over MCP", lambda: (
        app.tool("upsert_project", name=PROJECT, description="Vegetables on a balcony")["name"] == PROJECT, PROJECT))

    ids: dict[str, str] = {}

    def link() -> tuple[bool, Any]:
        answer = app.capture(json={"url": f"Look at this {web}/planters?utm_source=x"})
        ids["link"] = saved(answer)
        # The iPhone Shortcut looks for the word "accepted"; renaming it breaks every installed Shortcut.
        state = wait_done(ids["link"])
        return answer.json()["status"] == "accepted" and state[1] is None, (answer.json()["status"], state[0])

    check("link: accepted, fetched, described, rated", link)

    def repeated() -> tuple[bool, Any]:
        before = len(World.model_calls)
        again = saved(app.capture(json={"url": f"{web}/planters/#comments"}))
        time.sleep(0.5)
        rows = db.execute("SELECT count(*) FROM saves WHERE url LIKE %s", (f"{web}/planters%",)).fetchone()[0]
        calls = len(World.model_calls) - before
        return again == ids["link"] and rows == 1 and calls == 0, f"{rows} row, {calls} new model calls"

    check("the same link again: no second save, no second bill", repeated)

    def text() -> tuple[bool, Any]:
        ids["text"] = saved(app.capture(json={"text": "Basil likes\x00 its tops pinched", "title": "Basil"}))
        return wait_done(ids["text"])[1] is None, row(ids["text"], "content_text")[0]

    check("selected text with a zero character", text)

    def photo() -> tuple[bool, Any]:
        image, buffer = Image.new("RGB", (400, 200), "green"), io.BytesIO()
        exif = image.getexif()
        exif[0x0112] = 6  # "turn me 90 degrees", as phones write it
        image.save(buffer, "JPEG", exif=exif)
        ids["photo"] = saved(app.capture(files={"image": ("p.jpg", buffer.getvalue(), "image/jpeg")}))
        state = wait_done(ids["photo"])
        left = list((app.work / "images" / "incoming").glob("*"))
        return state[1] is None and World.image_sizes[-1] == (200, 400) and not left, f"model saw {World.image_sizes[-1]}, {len(left)} originals left"

    check("photo: upright for the model, original removed", photo)

    def blocked() -> tuple[bool, Any]:
        ids["blocked"] = saved(app.capture(json={"url": f"{web}/blocked/offer"}))
        wait_done(ids["blocked"])
        listed = [s["error"] for s in app.tool("list_failed_saves") if s["id"] == ids["blocked"]]
        retry = saved(app.capture(json={"url": f"{web}/blocked/offer", "page_text": "Winter tyres, size 205", "title": "Tyres"}))
        state = wait_done(retry)
        return bool(listed) and "403" in listed[0] and retry == ids["blocked"] and state[1] is None, (listed, state[0])

    check("page that refuses the server: visible as failed, then saved from the browser's text", blocked)

    def found() -> tuple[bool, Any]:
        # The whole point: what was saved comes back when asked for in other words.
        wanted = {"link": "keeping plants alive while on holiday", "text": "pinching herbs", "blocked": "winter tyres"}
        first = {key: app.tool("search_saves", query=query)[0]["id"] == ids[key] for key, query in wanted.items()}
        full = app.tool("get_save", save_id=ids["link"])
        return all(first.values()) and "overflow hole" in full["content_text"] and "Menu Home" not in full["content_text"], first

    check("search over MCP finds each save first, get_save has the full text", found)
    check("rating shows in top_saves", lambda: (
        ids["link"] in [s["id"] for s in app.tool("top_saves", project=PROJECT, min_score=7)], "rated 8"))
    check("a refused call says why", lambda: ("unknown status 'new'" in (e := app.tool("list_recent", status="new")), e))

    def same_post() -> tuple[bool, Any]:
        db.execute("INSERT INTO saves (source_type, url, title, processed_at) VALUES ('link', 'https://x.com/i/status/42', 'Post', now())")
        answer = app.http.post("/related", headers={"Authorization": f"Bearer {app.token}"}, json={"url": "https://x.com/someone/status/42"})
        return [s["title"] for s in answer.json()["already_saved"]] == ["Post"], f"{len(answer.json()['already_saved'])} saved"

    check("extension: a post imported from X bookmarks is recognised on its page", same_post)

    def decided() -> tuple[bool, Any]:
        app.tool("set_status", save_id=ids["text"], status="przejrzany")
        logged = db.execute("SELECT old_status, new_status FROM status_log").fetchall()
        counted = dict(db.execute("SELECT tool, calls FROM tool_calls WHERE client = 'verify'").fetchall())
        return logged == [("nowy", "przejrzany")] and counted.get("search_saves") == 3, (logged, counted.get("search_saves"))

    check("status change logged, tool calls counted", decided)

    def restart() -> tuple[bool, Any]:
        app.stop()
        waiting = db.execute("INSERT INTO saves (source_type, url) VALUES ('link', %s) RETURNING id", (f"{web}/waiting",)).fetchone()[0]
        app.start()
        return wait_done(str(waiting))[1] is None, "a save accepted before the restart was processed after it"

    check("restart picks up waiting saves", restart)
    check("doctor", lambda: ((r := app.run_module("app.doctor", "--no-llm")).returncode == 0, r.stdout.decode().strip().splitlines()[-1]))

    def exported() -> tuple[bool, Any]:
        archive = zipfile.ZipFile(io.BytesIO(app.run_module("app.export").stdout))
        notes = [n for n in archive.namelist() if n.startswith("markdown/")]
        total = db.execute("SELECT count(*) FROM saves").fetchone()[0]
        return len(set(notes)) == total and any(n.startswith("images/") for n in archive.namelist()), f"{len(notes)} notes for {total} saves"

    check("export holds every save", exported)

    def clean_log() -> tuple[bool, Any]:
        app.http.get(f"/mcp/{app.mcp_secret}")
        app.http.get("/health", params={"token": app.token})
        time.sleep(0.3)
        log = app.log()
        leaked = [name for name, value in (("capture token", app.token), ("MCP secret", app.mcp_secret), ("model key", "verify-key")) if value in log]
        tracebacks = log.count("Traceback (most recent call last)") - log.count("The above exception was the direct cause") - log.count("During handling of the above exception")
        # Exactly one error is expected: the page that answers 403.
        return not leaked and "***" in log and tracebacks == 1, f"leaked: {leaked or 'nothing'}, errors in the log: {tracebacks} (1 expected)"

    check("no secrets and no unexpected errors in the log", clean_log)


def main() -> int:
    parser = argparse.ArgumentParser(description="End-to-end check of Chilli on a temporary database")
    parser.add_argument("--repo", type=Path, default=HERE, help="the copy of the code to check (default: this one)")
    parser.add_argument("--keep", action="store_true", help="keep the temporary folder with the service log")
    args = parser.parse_args()
    repo, started, check = args.repo.resolve(), time.monotonic(), Checks()

    # A venv from before a version bump tests other libraries than the server runs.
    pins = dict(line.split("==") for line in (repo / "constraints.txt").read_text().splitlines() if re.match(r"^[\w.\[\]-]+==[\w.]+$", line))
    old = [f"{name} {version(name)} (pinned {pins[name]})" for name in ("fastapi", "mcp", "psycopg", "pydantic", "openai") if name in pins and version(name) != pins[name]]
    check("library versions as pinned", lambda: (not old, "; ".join(old) or "yes"))

    work = Path(tempfile.mkdtemp(prefix="chilli-verify-"))
    world = ThreadingHTTPServer(("127.0.0.1", 0), World)
    threading.Thread(target=world.serve_forever, daemon=True).start()
    postgres = pgserver.get_server(work / "pg", cleanup_mode="delete")
    app = Chilli(repo, work, world.server_address[1], postgres.get_uri())
    try:
        with psycopg.connect(postgres.get_uri(), autocommit=True) as db:
            # Start from the oldest schema, so every run is also an upgrade like the one on a server.
            db.execute((repo / "tests" / "fixtures" / "schema_mvp.sql").read_text())
            db.execute("INSERT INTO saves (source_type, title, processed_at) VALUES ('link', 'old row', now())")
            app.start()
            verify(app, db, f"http://127.0.0.1:{world.server_address[1]}", check)
    finally:
        app.stop()
        world.shutdown()
        postgres.cleanup()
        if args.keep:
            print(f"kept: {app.log_path}")
        else:
            shutil.rmtree(work, ignore_errors=True)
    print(f"\n{'PASSED' if not check.failed else f'FAILED: {check.failed} check(s)'} in {time.monotonic() - started:.0f} s, code: {repo}")
    return 1 if check.failed else 0


if __name__ == "__main__":
    sys.exit(main())
