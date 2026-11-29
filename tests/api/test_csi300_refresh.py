"""HTTP contract for the explicit, durable CSI 300 refresh action."""

from __future__ import annotations

from datetime import datetime, timedelta
from threading import Event
from time import monotonic, sleep

from fastapi.testclient import TestClient

from finscope.api.main import create_app
from finscope.config import Settings
from finscope.data.models import Csi300Constituent
from finscope.models import SourceReference
from finscope.services.csi300_cache_refresh import (
    Csi300CacheRefreshService,
    Csi300RefreshOneResult,
)
from finscope.storage import SQLiteRepository


NOW = datetime(2026, 7, 28, 12, 0)


def _directory(repository: SQLiteRepository) -> None:
    source = SourceReference(
        source_id="csi300-api-source", source_type="market", title="沪深300目录", published_at=NOW,
    )
    members = [
        Csi300Constituent(
            ts_code=f"{index:06d}.SZ" if index < 300 else "600000.SH",
            name=f"成分股{index}", as_of=NOW, source_id=source.source_id,
        )
        for index in range(1, 300)
    ] + [
        Csi300Constituent(
            ts_code="600000.SH", name="浦发银行", as_of=NOW, source_id=source.source_id,
        )
    ]
    repository.replace_csi300_constituents(members, source=source, synced_at=NOW)


def _client(tmp_path) -> tuple[TestClient, SQLiteRepository]:
    settings = Settings(database_path=tmp_path / "api.sqlite3", tushare_token="configured")
    repository = SQLiteRepository(settings.database_path)
    return TestClient(create_app(settings=settings, repository=repository)), repository


def test_start_returns_queued_run_before_the_blocking_refresher_finishes(tmp_path) -> None:
    client, repository = _client(tmp_path)
    _directory(repository)
    entered, release = Event(), Event()

    def refresh_one(_ts_code: str, _name: str) -> Csi300RefreshOneResult:
        entered.set()
        release.wait(timeout=5)
        return Csi300RefreshOneResult.succeeded()

    client.app.state.csi300_refresh_service = Csi300CacheRefreshService(
        repository, refresh_one=refresh_one, now=lambda: NOW,
    )
    try:
        response = client.post("/api/v1/scans/csi300/refresh")

        assert response.status_code == 200
        payload = response.json()["data"]
        assert payload["operation"] == "csi300_cache_refresh"
        assert payload["status"] == "queued"
        assert payload["details"]["total_count"] == 300
        assert entered.wait(timeout=2)
        run = repository.get_csi300_cache_refresh_run(payload["details"]["run_id"])
        assert run is not None and run.status in {"queued", "running"}
    finally:
        release.set()
        client.close()


def test_start_rejects_a_missing_tushare_token_without_creating_a_run(tmp_path) -> None:
    settings = Settings(database_path=tmp_path / "api.sqlite3")
    repository = SQLiteRepository(settings.database_path)
    _directory(repository)
    with TestClient(create_app(settings=settings, repository=repository)) as client:
        response = client.post("/api/v1/scans/csi300/refresh")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "operation": "csi300_cache_refresh", "status": "unavailable",
        "error_code": "provider_not_configured", "details": {},
    }
    assert repository.get_latest_csi300_cache_refresh_run() is None


def test_start_rejects_an_unverified_or_incomplete_directory(tmp_path) -> None:
    client, _repository = _client(tmp_path)
    try:
        response = client.post("/api/v1/scans/csi300/refresh")
    finally:
        client.close()

    assert response.status_code == 200
    assert response.json()["data"]["error_code"] == "csi300_directory_unavailable"


def test_stop_then_resume_reuses_the_durable_run_and_dispatches_in_background(tmp_path) -> None:
    client, repository = _client(tmp_path)
    _directory(repository)
    entered, release = Event(), Event()

    def refresh_one(_ts_code: str, _name: str) -> Csi300RefreshOneResult:
        entered.set()
        release.wait(timeout=5)
        return Csi300RefreshOneResult.succeeded()

    service = Csi300CacheRefreshService(repository, refresh_one=refresh_one, now=lambda: NOW)
    run = service.create_run(run_id="csi300-resume-api")
    client.app.state.csi300_refresh_service = service
    try:
        stopped = client.post(f"/api/v1/scans/csi300/refresh/{run.run_id}/stop")
        resumed = client.post(f"/api/v1/scans/csi300/refresh/{run.run_id}/resume")

        assert stopped.status_code == 200
        assert stopped.json()["data"]["status"] == "stopped"
        assert resumed.status_code == 200
        assert resumed.json()["data"]["status"] == "queued"
        assert entered.wait(timeout=2)
    finally:
        release.set()
        client.close()


def test_resume_recovers_a_crashed_running_lease_and_completes_the_full_directory(tmp_path) -> None:
    client, repository = _client(tmp_path)
    _directory(repository)
    service = Csi300CacheRefreshService(
        repository, refresh_one=lambda *_: Csi300RefreshOneResult.succeeded(),
        now=lambda: NOW + timedelta(seconds=2),
    )
    run = service.create_run(run_id="csi300-crashed-api")
    repository.claim_next_csi300_cache_refresh_item(
        run.run_id, "crashed-api-worker", NOW, lease_seconds=1,
    )
    client.app.state.csi300_refresh_service = service
    try:
        response = client.post(f"/api/v1/scans/csi300/refresh/{run.run_id}/resume")
        deadline = monotonic() + 15
        latest = repository.get_csi300_cache_refresh_run(run.run_id)
        while latest is not None and latest.status not in {"completed", "partial"} and monotonic() < deadline:
            sleep(0.05)
            latest = repository.get_csi300_cache_refresh_run(run.run_id)
    finally:
        client.close()

    assert response.status_code == 200
    assert response.json()["data"]["status"] == "queued"
    assert latest is not None and latest.status == "completed"
    assert latest.succeeded_count == 300


def test_resume_returns_stable_error_without_stealing_a_live_lease(tmp_path) -> None:
    client, repository = _client(tmp_path)
    _directory(repository)
    service = Csi300CacheRefreshService(
        repository, refresh_one=lambda *_: Csi300RefreshOneResult.succeeded(), now=lambda: NOW,
    )
    run = service.create_run(run_id="csi300-live-api")
    repository.claim_next_csi300_cache_refresh_item(
        run.run_id, "live-api-worker", NOW, lease_seconds=60,
    )
    client.app.state.csi300_refresh_service = service
    try:
        response = client.post(f"/api/v1/scans/csi300/refresh/{run.run_id}/resume")
    finally:
        client.close()

    assert response.status_code == 200
    assert response.json()["data"]["error_code"] == "refresh_run_lease_active"
    latest = repository.get_csi300_cache_refresh_run(run.run_id)
    assert latest is not None and latest.status == "running"


def test_latest_refresh_status_is_read_only_and_never_dispatches_an_action(api_client, api_repository) -> None:
    _directory(api_repository)

    class ExplodingActions:
        def __getattr__(self, _name):
            raise AssertionError("GET must not construct or call ActionService")

    api_client.app.state.action_service = ExplodingActions()
    response = api_client.get("/api/v1/operations/csi300-refresh/latest")

    assert response.status_code == 200
    assert response.json()["data"]["latest_csi300_refresh"] is None
