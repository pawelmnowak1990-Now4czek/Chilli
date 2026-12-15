"""API documentation (/docs, /redoc, /openapi.json) is off on a production instance (API_DOCS)."""

import importlib
from collections.abc import Callable, Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

import app.main
from app.config import Settings, settings

DOC_PATHS = ["/docs", "/redoc", "/openapi.json"]


@pytest.fixture
def client_for(db_conn: psycopg.Connection) -> Iterator[Callable[..., TestClient]]:
    """Builds the app again with the given ENV and API_DOCS.

    The documentation addresses are fixed when app/main.py creates the app, so changing the setting
    afterwards does nothing; the module is re-imported (importlib.reload) instead. Afterwards the
    settings are put back and the module re-imported once more, so other tests get the usual app.
    """
    saved = (settings.env, settings.api_docs)

    def build(env: str, api_docs: str = "") -> TestClient:
        settings.env, settings.api_docs = env, api_docs
        return TestClient(importlib.reload(app.main).app)

    yield build
    settings.env, settings.api_docs = saved
    importlib.reload(app.main)


@pytest.mark.parametrize("env", ["production", "prod", " Production "])
def test_production_hides_the_docs(client_for: Callable[..., TestClient], env: str) -> None:
    client = client_for(env)
    for path in DOC_PATHS:
        assert client.get(path).status_code == 404, path
    assert client.get("/health").status_code == 200


def test_dev_serves_the_docs(client_for: Callable[..., TestClient]) -> None:
    client = client_for("dev")
    for path in DOC_PATHS:
        assert client.get(path).status_code == 200, path
    assert client.get("/health").status_code == 200


def test_api_docs_true_overrides_production(client_for: Callable[..., TestClient]) -> None:
    client = client_for("production", "true")
    for path in DOC_PATHS:
        assert client.get(path).status_code == 200, path


def test_api_docs_false_overrides_dev(client_for: Callable[..., TestClient]) -> None:
    client = client_for("dev", "false")
    for path in DOC_PATHS:
        assert client.get(path).status_code == 404, path


def test_api_docs_setting_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("API_DOCS", " TRUE ")
    assert Settings(_env_file=None).api_docs_enabled() is True  # type: ignore[call-arg]
    monkeypatch.setenv("API_DOCS", "")
    assert Settings(_env_file=None).api_docs_enabled() is False  # type: ignore[call-arg]


def test_api_docs_rejects_unknown_values(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("API_DOCS", "maybe")
    with pytest.raises(ValueError, match="API_DOCS"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_defaults_keep_the_docs_on_outside_production() -> None:
    """Default ENV is dev, and the shipped .env.example (ENV=dev, API_DOCS empty) keeps the docs on."""
    assert Settings.model_fields["env"].default == "dev"
    assert Settings(_env_file=".env.example").api_docs_enabled() is True  # type: ignore[call-arg]
