from __future__ import annotations

from datetime import datetime, timedelta
from threading import Barrier, Event, Lock, Thread
from time import sleep

import pytest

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
        source_id="csi300-source",
        source_type="market",
        title="沪深300目录",
        published_at=NOW,
    )
    members = [
        Csi300Constituent(
            ts_code=f"{index:06d}.SZ" if index < 300 else "600000.SH",
            name=f"成分股{index}",
            as_of=NOW,
            source_id=source.source_id,
        )
        for index in range(1, 300)
    ]
    members.append(
        Csi300Constituent(
            ts_code="600000.SH",
            name="浦发银行",
            as_of=NOW,
            source_id=source.source_id,
        )
    )
    repository.replace_csi300_constituents(members, source=source, synced_at=NOW)


def test_create_run_freezes_verified_directory_without_dispatching_workers(tmp_path) -> None:
    """The HTTP action needs a durable run before its background thread starts."""

    repository = SQLiteRepository(tmp_path / "csi300-create-only.sqlite3")
    _directory(repository)
    calls: list[str] = []
    service = Csi300CacheRefreshService(
        repository,
        refresh_one=lambda ts_code, _name: (
            calls.append(ts_code) or Csi300RefreshOneResult.succeeded()
        ),
        now=lambda: NOW,
    )

    run = service.create_run(run_id="csi300-create-only")

    assert run.status == "queued"
    assert run.total_count == 300
    assert repository.list_csi300_cache_refresh_items(run.run_id)[0].status == "pending"
    assert calls == []


def test_refresh_uses_default_two_workers_and_processes_each_frozen_member_once(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "csi300-cache-refresh.sqlite3")
    _directory(repository)
    calls: list[str] = []
    active = 0
    peak_active = 0
    lock = Lock()
    first_two_started = 0
    first_two_barrier = Barrier(2)

    def refresh_one(ts_code: str, name: str) -> Csi300RefreshOneResult:
        del name
        nonlocal active, first_two_started, peak_active
        with lock:
            calls.append(ts_code)
            active += 1
            peak_active = max(peak_active, active)
            first_two_started += 1
            should_wait = first_two_started <= 2
        if should_wait:
            first_two_barrier.wait(timeout=2)
        sleep(0.001)
        with lock:
            active -= 1
        if ts_code == "000001.SZ":
            return Csi300RefreshOneResult(
                status="partial",
                domain_states={
                    "daily": "succeeded",
                    "financial": "partial",
                    "industry": "succeeded",
                    "valuation": "unavailable",
                    "risk": "succeeded",
                },
                scorecard_recalculated=True,
                error_code="valuation_source_unavailable",
            )
        return Csi300RefreshOneResult.succeeded()

    service = Csi300CacheRefreshService(
        repository,
        refresh_one=refresh_one,
        now=lambda: NOW,
    )

    run = service.create_and_run(run_id="csi300-refresh-test")

    assert run.status == "partial"
    assert run.succeeded_count == 299
    assert run.partial_count == 1
    assert run.failed_count == 0
    assert len(calls) == 300
    assert len(set(calls)) == 300
    assert peak_active == 2
    persisted_items = repository.list_csi300_cache_refresh_items(run.run_id)
    partial = next(item for item in persisted_items if item.ts_code == "000001.SZ")
    assert partial.status == "partial"
    assert partial.financial_state == "partial"
    assert partial.valuation_state == "unavailable"
    assert partial.scorecard_recalculated is True
    assert partial.error_code == "valuation_source_unavailable"


def test_resume_and_run_recovers_a_stopped_persistent_run(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "csi300-cache-refresh-resume.sqlite3")
    _directory(repository)
    members = repository.list_csi300_constituents()
    repository.create_csi300_cache_refresh_run(
        "csi300-refresh-resume",
        members,
        "csi300-source",
        "a" * 64,
        NOW,
    )
    repository.request_stop_csi300_cache_refresh_run("csi300-refresh-resume", NOW)
    calls: list[str] = []

    def refresh_one(ts_code: str, name: str) -> Csi300RefreshOneResult:
        del name
        calls.append(ts_code)
        return Csi300RefreshOneResult.succeeded()

    service = Csi300CacheRefreshService(repository, refresh_one=refresh_one, now=lambda: NOW)

    run = service.resume_and_run("csi300-refresh-resume", stale_before=NOW)

    assert run.status == "completed"
    assert run.succeeded_count == 300
    assert len(calls) == 300


def test_resume_running_run_releases_expired_crash_leases_and_completes_all_members(tmp_path) -> None:
    """A process crash leaves running leases; one resume must reclaim them safely."""

    repository = SQLiteRepository(tmp_path / "csi300-refresh-crash-recovery.sqlite3")
    _directory(repository)
    members = repository.list_csi300_constituents()
    repository.create_csi300_cache_refresh_run(
        "csi300-refresh-crash-recovery", members, "csi300-source", "d" * 64, NOW,
    )
    claimed = repository.claim_next_csi300_cache_refresh_item(
        "csi300-refresh-crash-recovery", "crashed-worker", NOW, lease_seconds=1,
    )
    assert claimed is not None and claimed.status == "running"
    service = Csi300CacheRefreshService(
        repository,
        refresh_one=lambda *_: Csi300RefreshOneResult.succeeded(),
        now=lambda: NOW + timedelta(seconds=2),
    )

    run = service.resume_and_run("csi300-refresh-crash-recovery")

    assert run.status == "completed"
    assert run.succeeded_count == 300
    assert all(item.status == "succeeded" for item in repository.list_csi300_cache_refresh_items(run.run_id))


def test_resume_rejects_a_running_run_with_a_live_lease(tmp_path) -> None:
    """A second dispatcher must not steal an active process's item lease."""

    from finscope.storage.sqlite import Csi300CacheRefreshLeaseActiveError

    repository = SQLiteRepository(tmp_path / "csi300-refresh-live-lease.sqlite3")
    _directory(repository)
    members = repository.list_csi300_constituents()
    repository.create_csi300_cache_refresh_run(
        "csi300-refresh-live-lease", members, "csi300-source", "e" * 64, NOW,
    )
    repository.claim_next_csi300_cache_refresh_item(
        "csi300-refresh-live-lease", "live-worker", NOW, lease_seconds=60,
    )
    service = Csi300CacheRefreshService(
        repository, refresh_one=lambda *_: Csi300RefreshOneResult.succeeded(), now=lambda: NOW,
    )

    with pytest.raises(Csi300CacheRefreshLeaseActiveError):
        service.resume_run("csi300-refresh-live-lease")

    run = repository.get_csi300_cache_refresh_run("csi300-refresh-live-lease")
    assert run is not None and run.status == "running"


def test_resume_does_not_reclaim_an_expired_lease_owned_by_this_process(tmp_path) -> None:
    """An overlong provider call is not a crashed process while its dispatcher is active."""

    from finscope.storage.sqlite import Csi300CacheRefreshLeaseActiveError

    repository = SQLiteRepository(tmp_path / "csi300-refresh-active-dispatcher.sqlite3")
    _directory(repository)
    members = repository.list_csi300_constituents()
    repository.create_csi300_cache_refresh_run(
        "csi300-refresh-active-dispatcher", members, "csi300-source", "f" * 64, NOW,
    )
    current = [NOW]
    entered, release = Event(), Event()

    def refresh_one(*_args) -> Csi300RefreshOneResult:
        entered.set()
        release.wait(timeout=5)
        return Csi300RefreshOneResult.succeeded()

    service = Csi300CacheRefreshService(
        repository, refresh_one=refresh_one, lease_seconds=1, now=lambda: current[0],
    )
    worker = Thread(target=lambda: service.run("csi300-refresh-active-dispatcher"))
    worker.start()
    assert entered.wait(timeout=2)
    current[0] = NOW + timedelta(seconds=2)
    try:
        with pytest.raises(Csi300CacheRefreshLeaseActiveError):
            service.resume_run("csi300-refresh-active-dispatcher")
    finally:
        release.set()
        worker.join(timeout=15)

    assert not worker.is_alive()


def test_duplicate_launches_share_one_two_worker_dispatcher(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "csi300-cache-refresh-single-flight.sqlite3")
    _directory(repository)
    members = repository.list_csi300_constituents()
    repository.create_csi300_cache_refresh_run(
        "csi300-refresh-single-flight",
        members,
        "csi300-source",
        "b" * 64,
        NOW,
    )
    active = 0
    peak_active = 0
    entered = Event()
    release = Event()
    lock = Lock()

    def refresh_one(ts_code: str, name: str) -> Csi300RefreshOneResult:
        del ts_code, name
        nonlocal active, peak_active
        with lock:
            active += 1
            peak_active = max(peak_active, active)
            entered.set()
        release.wait(timeout=5)
        with lock:
            active -= 1
        return Csi300RefreshOneResult.succeeded()

    service = Csi300CacheRefreshService(repository, refresh_one=refresh_one, now=lambda: NOW)
    first = Thread(target=lambda: service.run("csi300-refresh-single-flight"))
    first.start()
    assert entered.wait(timeout=2)

    duplicate_result: list[object] = []
    duplicate_thread = Thread(
        target=lambda: duplicate_result.append(service.run("csi300-refresh-single-flight"))
    )
    duplicate_thread.start()
    sleep(0.05)
    release.set()
    first.join(timeout=15)
    duplicate_thread.join(timeout=15)

    assert not first.is_alive()
    assert not duplicate_thread.is_alive()
    duplicate = duplicate_result[0]
    assert duplicate.status in {"queued", "running", "completed"}
    assert peak_active <= 2


def test_dispatcher_completes_run_when_item_finish_persistence_fails(tmp_path, monkeypatch) -> None:
    repository = SQLiteRepository(tmp_path / "csi300-cache-refresh-finish-failure.sqlite3")
    _directory(repository)
    members = repository.list_csi300_constituents()
    repository.create_csi300_cache_refresh_run(
        "csi300-refresh-finish-failure",
        members,
        "csi300-source",
        "c" * 64,
        NOW,
    )
    service = Csi300CacheRefreshService(
        repository,
        refresh_one=lambda *_: Csi300RefreshOneResult.succeeded(),
        now=lambda: NOW,
    )
    original_finish = repository.finish_csi300_cache_refresh_item
    failed_once = False

    def fail_once(*args, **kwargs):
        nonlocal failed_once
        if not failed_once:
            failed_once = True
            raise RuntimeError("disk write failed")
        return original_finish(*args, **kwargs)

    monkeypatch.setattr(repository, "finish_csi300_cache_refresh_item", fail_once)

    with pytest.raises(RuntimeError, match="disk write failed"):
        service.run("csi300-refresh-finish-failure")

    run = repository.get_csi300_cache_refresh_run("csi300-refresh-finish-failure")
    assert run is not None
    assert run.status == "partial"
    assert run.error_code == "unfinished_items"
