"""Fixtures for the FastAPI boundary tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from finscope.api.main import create_app
from finscope.config import Settings
from finscope.storage import SQLiteRepository


@pytest.fixture
def api_client(tmp_path):
    """Provide an API wired to a disposable local SQLite cache."""

    settings = Settings(
        environment="test",
        database_path=tmp_path / "finscope-api.sqlite3",
        app_version="test-version",
    )
    repository = SQLiteRepository(settings.database_path)
    with TestClient(create_app(settings=settings, repository=repository)) as client:
        yield client


@pytest.fixture
def api_repository(api_client) -> SQLiteRepository:
    """Expose the same disposable cache wired into ``api_client``."""

    return api_client.app.state.repository
