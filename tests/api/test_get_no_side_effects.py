"""Regression tests that protect the read-only GET contract."""

from __future__ import annotations

import builtins

from datetime import datetime

from fastapi.testclient import TestClient

from finscope.api.main import create_app
from finscope.config import Settings
from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.storage import SQLiteRepository
from finscope.watchlist import WatchlistEntry


def test_default_get_dependencies_do_not_create_missing_sqlite_cache(tmp_path) -> None:
    """A browser GET must report an unavailable cache, never bootstrap one.

    This intentionally constructs the app without repository injection, which
    exercises the production dependency path rather than the seeded test
    fixture.  The configured database and its parent directory do not exist.
    """

    database_path = tmp_path / "missing-cache" / "finscope.sqlite3"
    settings = Settings(environment="test", database_path=database_path, app_version="test-version")

    with TestClient(create_app(settings=settings), raise_server_exceptions=False) as client:
        health = client.get("/api/v1/operations/health")
        overview = client.get("/api/v1/overview")

    assert health.status_code == 503
    assert overview.status_code == 503
    assert health.json() == {
        "data": None,
        "error": {"code": "cache_unavailable", "message": "本地缓存尚未初始化"},
    }
    assert overview.json() == health.json()
    assert not database_path.exists()
    assert not database_path.parent.exists()


def test_default_get_dependencies_read_existing_cache_without_schema_bootstrap(tmp_path) -> None:
    """The default production dependency remains usable after explicit cache setup."""

    database_path = tmp_path / "existing-cache" / "finscope.sqlite3"
    seeded_repository = SQLiteRepository(database_path)
    seeded_repository.upsert_securities([Security(ts_code="600519.SH", name="贵州茅台")])
    settings = Settings(environment="test", database_path=database_path, app_version="test-version")

    with TestClient(create_app(settings=settings), raise_server_exceptions=False) as client:
        response = client.get("/api/v1/operations/health")

    assert response.status_code == 200
    assert response.json()["data"]["schema_ready"] is True


def test_health_get_does_not_import_provider_or_llm_modules(api_client, monkeypatch) -> None:
    """The request must stay local even when forbidden imports are made fatal.

    The import guard observes attempts rather than inspecting ``sys.modules``;
    consequently it remains meaningful whether another test preloaded a module.
    """

    forbidden_prefixes = (
        "finscope.data.provider",
        "finscope.data.tushare",
        "finscope.data.akshare",
        "finscope.agents",
        "finscope.graph.live",
    )
    attempted: list[str] = []
    original_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name.startswith(forbidden_prefixes):
            attempted.append(name)
            raise AssertionError(f"health GET must not import {name}")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", guarded_import)

    response = api_client.get("/api/v1/operations/health")

    assert response.status_code == 200
    assert attempted == []


def test_read_routes_never_import_external_clients_or_mutate_sqlite(api_client, api_repository, monkeypatch) -> None:
    """Repeated browser reads remain pure local projections of saved cache rows."""

    code = "600519.SH"
    now = datetime(2026, 7, 25, 18, 0)
    api_repository.upsert_securities([Security(ts_code=code, name="贵州茅台")])
    api_repository.upsert_security_directory([Security(ts_code=code, name="贵州茅台")])
    api_repository.upsert_watchlist_entry(WatchlistEntry(ts_code=code, name="贵州茅台"))
    api_repository.upsert_sources([SourceReference(
        source_id="local-market", source_type="market", title="本地缓存", published_at=now,
    )])
    api_repository.upsert_daily_bars([DailyBar(
        ts_code=code, traded_at=now, open=100, high=101, low=99, close=100, volume=1000,
        source_id="local-market",
    )])
    with api_repository._connection() as connection:
        before = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("daily_bars", "sources", "watchlist", "research_scorecards", "research_runs", "notifications")
        }

    forbidden_prefixes = (
        "finscope.data.provider", "finscope.data.tushare", "finscope.data.akshare",
        "finscope.services.sync", "finscope.agents", "finscope.graph.live",
    )
    attempted: list[str] = []
    original_import = builtins.__import__

    def guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name.startswith(forbidden_prefixes):
            attempted.append(name)
            raise AssertionError(f"GET must not import {name}")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    paths = ("/api/v1/overview", "/api/v1/stocks?query=600519", f"/api/v1/stocks/{code}/workbench",
             "/api/v1/research-runs", "/api/v1/notifications", "/api/v1/operations/scans/latest")
    for _ in range(2):
        for path in paths:
            assert api_client.get(path).status_code == 200

    with api_repository._connection() as connection:
        after = {
            table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in before
        }
    assert attempted == []
    assert after == before
