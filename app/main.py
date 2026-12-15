"""Entry point of the Chilli service.

Only the app is assembled here: /health, /capture, /related and the MCP server.
The logic of each address lives in its own file (app/capture.py, app/related.py, app/mcp_server.py).
"""

import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__, capture, curator_schedule, db, feeds, language, mcp_server, processing, related, x_bookmarks, x_routes
from app.config import settings

# Messages from background processing (INFO and above) go to `docker compose logs api`.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


class HideSecretFilter(logging.Filter):
    """Uvicorn logs the path of every request, including the old MCP address with the secret.
    This filter replaces the secret with *** before the entry reaches the log, and the capture token
    too, in case someone puts it into an address by hand (e.g. /x/connect?token=...)."""

    def filter(self, record: logging.LogRecord) -> bool:
        secrets = [s for s in (settings.mcp_secret, settings.capture_token) if s]
        if secrets and isinstance(record.args, tuple):
            args = []
            for arg in record.args:
                if isinstance(arg, str):
                    for secret in secrets:
                        arg = arg.replace(secret, "***")
                args.append(arg)
            record.args = tuple(args)
        return True


logging.getLogger("uvicorn.access").addFilter(HideSecretFilter())

# Without MCP_SECRET the MCP server is not exposed at all (instead of running at a guessable address).
mcp_app = mcp_server.build_app() if settings.mcp_secret else None


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Code before `yield` runs when the service starts, code after `yield` when it shuts down.

    - The log names the active CONTENT_LANGUAGE, so it is clear in which language saves are described.
    - First, missing columns are added to the database (app/db.py apply_schema).
    - Pending saves are finished in a separate thread, so the service accepts new ones right away
      (daemon=True: the thread does not block shutdown).
    - Another thread fetches subscribed RSS feeds every few hours (app/feeds.py).
    - With the X import on, one more thread fetches new X bookmarks (app/x_bookmarks.py).
    - With CURATOR_ENABLED, one more thread runs the curator once a night (app/curator_schedule.py).
    - The MCP server needs its session manager running for the lifetime of the app.
    """
    language.log_active_language()
    try:
        db.apply_schema()
    except Exception:
        # Without a database the service cannot save anything anyway; /health shows db: error. Startup goes on.
        logging.getLogger(__name__).exception("could not update the database schema")
    threading.Thread(target=processing.process_pending, daemon=True).start()
    feeds.start_background_polling()
    # Only with X_CLIENT_ID and X_CLIENT_SECRET set (app/x_bookmarks.py).
    x_bookmarks.start_background_polling()
    curator_schedule.start_background_schedule()
    if mcp_app is None:
        yield
    else:
        async with mcp_server.server.session_manager.run():
            yield


# The API documentation pages need no token, so a production server does not serve them (API_DOCS
# in app/config.py). None tells FastAPI not to create that address at all, so it answers 404.
docs_on = settings.api_docs_enabled()

# The app object. Uvicorn (the server) looks for it under the name `app.main:app`.
app = FastAPI(
    title="Chilli",
    version=__version__,
    lifespan=lifespan,
    docs_url="/docs" if docs_on else None,
    redoc_url="/redoc" if docs_on else None,
    openapi_url="/openapi.json" if docs_on else None,
)

# A router is a group of addresses defined in another file; here it is attached to the app.
app.include_router(capture.router)
app.include_router(related.router)
# /x/connect and /x/callback; they answer 404 while the X import is off.
app.include_router(x_routes.router)


@app.get("/health")
def health() -> dict[str, str]:
    """Returns the status of the service and the database. Used for a manual check after deploying."""
    return {"status": "ok", "env": settings.env, "db": "ok" if db.check() else "error"}


# The MCP server is mounted last: "/" only catches what the addresses above did not handle,
# and the MCP server itself answers only under /mcp with the secret (everything else gets 404 or 401).
if mcp_app is not None:
    app.mount("/", mcp_app)
