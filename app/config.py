"""Service configuration read from environment variables (the .env file).

Everything that differs between a laptop and the server, or is a secret, goes here rather
than into the code. That way changing the model or a key does not touch any logic.
"""

from datetime import time
from zoneinfo import ZoneInfo

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Field names match the variable names in .env (case does not matter).
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Free label shown by /health. setup.sh writes "production"; it also decides the API_DOCS default.
    env: str = "dev"

    # Whether /docs, /redoc and /openapi.json are served. They need no token, so on a public server
    # they show anyone the full API and the Chilli version. Empty = automatic: off when ENV is
    # production or prod, on otherwise (a laptop, tests). true or false forces it either way.
    # A plain str rather than bool, so that "empty" can mean "decide from ENV".
    api_docs: str = ""

    # Public address of this server, e.g. https://chilli.example.com (no trailing slash).
    # The MCP server only accepts requests for this host (app/public_url.py), and the address is
    # included in the User-Agent when fetching pages. Empty = local use only.
    public_url: str = ""

    # Database connection; set automatically in docker compose.
    database_url: str = ""

    # Token the phone shortcut (iPhone or Android) sends in a header with every capture.
    capture_token: str = ""

    # MCP server secret. The client sends it in the `Authorization: Bearer <secret>` header on /mcp.
    mcp_secret: str = ""
    # Whether the old /mcp/<secret> address still works. Once the connector uses the header: false.
    mcp_secret_in_url: bool = True

    # Language in which the model writes titles, summaries, tags and rating reasons, as an ISO 639-1
    # code (pl, en, de...). Transcribed text stays in its original language. See app/language.py.
    content_language: str = "en"
    # How prompts refer to the person who saves things; empty = "the owner".
    owner_name: str = ""

    # Model provider (app/llm/factory.py): "anthropic" (Claude) or "openai" (any server with an
    # OpenAI-compatible API: OpenAI, OpenRouter, Gemini, Ollama, LM Studio, vLLM).
    # A plain str rather than Literal, so an empty LLM_PROVIDER= line means the default instead
    # of a startup error; unknown values are rejected in the factory.
    llm_provider: str = "anthropic"
    # Model for text (links, rating) and, unless LLM_VISION_MODEL is set, for screenshots.
    llm_model: str = ""
    llm_vision_model: str = ""
    llm_api_key: str = ""
    # Server address for provider openai, e.g. http://ollama:11434/v1. Empty = OpenAI itself.
    llm_base_url: str = ""

    # Older names, still read for compatibility: with LLM_* empty, provider anthropic uses
    # ANTHROPIC_API_KEY and VISION_MODEL (empty = default model from app/llm/factory.py).
    anthropic_api_key: str = ""
    vision_model: str = ""
    # How hard Claude should "think": low is enough to transcribe and summarize a screenshot.
    # Anthropic only; ignored by provider openai.
    vision_effort: str = "low"

    # Local embedding model; switching to a model with a different dimension requires changing
    # the database column.
    embedding_model: str = "intfloat/multilingual-e5-small"
    # Where the embedding model files live. In Docker the model is downloaded when the image is built.
    embedding_cache_dir: str = "/srv/models"

    # Directory for downscaled copies of screenshots.
    images_dir: str = "/data/images"

    # Longer side of the stored screenshot copy (and of the image sent to Claude). 1568 px is the
    # value older Claude model docs gave as a sensible maximum; not verified for the current model.
    # If small text is misread, raise IMAGE_MAX_SIDE in .env.
    image_max_side: int = 1568

    # Largest accepted image in MB. An iPhone screenshot is usually 2-6 MB.
    # nginx lets through up to 25 MB (deploy/nginx/chilli.conf.template), so this is lower.
    max_upload_mb: int = 15

    # Largest cosine distance (0 = identical) at which a save counts as related to the page
    # open in the browser extension (app/related.py). Lower = fewer, but more accurate.
    related_max_distance: float = 0.15

    # Largest cosine distance between a new save and an open knowledge gap (app/gaps.py) at which
    # the save is offered as a possible answer. Same scale as related_max_distance (a question
    # against a save), so the same tested value; lower = fewer, more accurate candidates.
    gap_match_distance: float = 0.15

    # Log searches that found nothing close (app/search_misses.py): no full-text hit and no save within
    # gap_match_distance of the query. Off by default, because it stores the text of the owner's questions.
    log_search_misses: bool = False

    # Curator (app/curator.py, run by hand with `python -m app.curator`): groups saves into topic notes.
    # Model for the curator; empty = the text model (LLM_MODEL). A cheaper model keeps the cost down.
    curator_model: str = ""
    # Hard limit on model calls in one run (grouping and note writing together): the cost limit.
    curator_max_topics: int = 10
    # How many saves a new topic needs before it gets a note.
    curator_min_saves: int = 3
    # Run the curator by itself once a night (app/curator_schedule.py). Off by default: every run
    # calls the model on the owner's key, so the owner turns it on knowingly.
    curator_enabled: bool = False
    # Local time of the nightly run (HH:MM, in TIMEZONE). Nights with nothing new cost nothing.
    curator_time: str = "03:30"

    # The owner's time zone (an IANA name such as Europe/Warsaw, America/New_York or UTC). It decides
    # what "today" means for reminders and the archive, the day in export file names, and the hour of
    # the nightly curator run. The default keeps instances set up before this setting unchanged.
    timezone: str = "Europe/Warsaw"

    # Whether the server may fetch pages and feeds on private, loopback or link-local addresses
    # (app/safe_urls.py). Off: a saved link, or a redirect from one, cannot make the server read its
    # own database container, the home network or a cloud metadata endpoint. Turn on only to save
    # pages from your own network.
    fetch_private_addresses: bool = False

    # How often, in hours, the service fetches subscribed RSS feeds (app/feeds.py). 0 disables it.
    feed_poll_hours: float = 6

    # X (Twitter) bookmarks import (app/x_bookmarks.py, docs/guides/x-bookmarks.md). Both empty =
    # the feature is off: /x/connect and /x/callback answer 404 and no poller thread starts.
    x_client_id: str = ""
    x_client_secret: str = ""
    # How often, in minutes, new bookmarks are fetched. 0 disables polling.
    x_bookmarks_poll_minutes: float = 30
    # First sync: true = import every bookmark X still returns (up to about 800);
    # false = only mark the current ones as seen, so only bookmarks added later come in.
    x_bookmarks_backfill: bool = False
    # How many photos attached to a saved X post are read with the vision model (app/processing.py).
    # Each photo is one model call. 0 = only the post text, as before 0.3.
    x_post_images: int = 4

    # Validators run when the settings are read, so a typo stops the service at startup with a
    # readable message instead of failing at 3:30 at night.
    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        value = value.strip()
        try:
            ZoneInfo(value)
        except (ValueError, KeyError) as error:  # ZoneInfoNotFoundError is a KeyError
            raise ValueError(f"TIMEZONE {value!r} is not a known time zone; use a name like Europe/Warsaw or UTC") from error
        return value

    @field_validator("api_docs")
    @classmethod
    def _docs_switch(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in ("", "true", "false"):
            raise ValueError(f"API_DOCS {value!r} must be true, false or empty (automatic)")
        return value

    @field_validator("curator_time")
    @classmethod
    def _clock_time(cls, value: str) -> str:
        parse_clock(value)
        return value.strip()

    def api_docs_enabled(self) -> bool:
        """API_DOCS if set, otherwise on everywhere except a production ENV."""
        if self.api_docs:
            return self.api_docs == "true"
        return self.env.strip().lower() not in ("production", "prod")

    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def curator_clock(self) -> time:
        return parse_clock(self.curator_time)


def parse_clock(value: str) -> time:
    """'3:30' or '03:30' -> time(3, 30). Raises ValueError with the setting's name otherwise."""
    try:
        hours, minutes = value.strip().split(":")
        return time(int(hours), int(minutes))
    except ValueError as error:
        raise ValueError(f"CURATOR_TIME {value!r} must be a time like 03:30") from error


# One shared instance imported by the rest of the code.
settings = Settings()
