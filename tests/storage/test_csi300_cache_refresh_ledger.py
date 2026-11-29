from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import sqlite3
from threading import Barrier

import pytest

from finscope.data.models import Csi300Constituent
from finscope.storage import (
    Csi300CacheRefreshItem,
    Csi300CacheRefreshLeaseActiveError,
    Csi300CacheRefreshRun,
    SQLiteRepository,
)


SOURCE_ID = "akshare-csi300-snapshot"
SNAPSHOT_HASH = "a" * 64


def _members(count: int = 300) -> list[Csi300Constituent]:
    return [
        Csi300Constituent(
            ts_code=f"{600000 + index:06d}.SH",
            name=f"成分股{index}",
            as_of=datetime(2026, 7, 28),
            source_id=SOURCE_ID,
        )
        for index in range(count)
    ]


def _create_run(
    repository: SQLiteRepository,
    *,
    run_id: str = "refresh-run-1",
    created_at: datetime = datetime(2026, 7, 28, 9, 0),
) -> Csi300CacheRefreshRun:
    return repository.create_csi300_cache_refresh_run(
        run_id,
        _members(),
        SOURCE_ID,
        SNAPSHOT_HASH,
        created_at,
    )


def test_file_repository_configures_wal_and_long_busy_timeout_for_two_worker_refreshes(tmp_path) -> None:
    """Two refresh workers must serialize SQLite writes instead of failing after 5 seconds."""

    repository = SQLiteRepository(tmp_path / "cache.sqlite3")

    with repository._connection() as connection:
        journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
        busy_timeout = connection.execute("PRAGMA busy_timeout").fetchone()[0]

    assert str(journal_mode).lower() == "wal"
    assert int(busy_timeout) >= 30_000


def _successful_domain_states() -> dict[str, str]:
    return {
        "daily": "succeeded",
        "financial": "succeeded",
        "industry": "succeeded",
        "valuation": "succeeded",
        "risk": "succeeded",
    }


def test_rejects_incomplete_or_duplicate_members_without_mutating_active_run(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    active = _create_run(repository)

    with pytest.raises(ValueError, match="exactly 300"):
        repository.create_csi300_cache_refresh_run(
            "invalid-299", _members(299), SOURCE_ID, SNAPSHOT_HASH, datetime(2026, 7, 28, 9, 1)
        )

    duplicate_members = _members()
    duplicate_members[-1] = duplicate_members[0]
    with pytest.raises(ValueError, match="unique"):
        repository.create_csi300_cache_refresh_run(
            "invalid-duplicate",
            duplicate_members,
            SOURCE_ID,
            SNAPSHOT_HASH,
            datetime(2026, 7, 28, 9, 2),
        )

    assert repository.get_latest_csi300_cache_refresh_run() == active
    assert len(repository.list_csi300_cache_refresh_items(active.run_id)) == 300


def test_creates_300_items_and_returns_existing_active_run(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    created = _create_run(repository)

    duplicate_request = repository.create_csi300_cache_refresh_run(
        "refresh-run-2",
        _members(),
        SOURCE_ID,
        SNAPSHOT_HASH,
        datetime(2026, 7, 28, 9, 5),
    )
    items = repository.list_csi300_cache_refresh_items(created.run_id)

    assert isinstance(created, Csi300CacheRefreshRun)
    assert created.status == "queued"
    assert created.member_count == 300
    assert created.total_count == 300
    assert duplicate_request == created
    assert len(items) == 300
    assert all(isinstance(item, Csi300CacheRefreshItem) for item in items)
    assert {item.status for item in items} == {"pending"}
    assert repository.list_csi300_cache_refresh_items("refresh-run-2") == []


def test_claims_one_item_atomically_and_increments_attempt(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    created = _create_run(repository)
    now = datetime(2026, 7, 28, 9, 10)

    claimed = repository.claim_next_csi300_cache_refresh_item(
        created.run_id, "worker-a", now, 45
    )

    assert claimed is not None
    assert claimed.ts_code == "600000.SH"
    assert claimed.status == "running"
    assert claimed.attempt_count == 1
    assert claimed.lease_owner == "worker-a"
    assert claimed.lease_expires_at == now + timedelta(seconds=45)
    run = repository.get_csi300_cache_refresh_run(created.run_id)
    assert run is not None
    assert run.status == "running"
    assert run.started_at == now


def test_two_independent_connections_never_claim_the_same_item(tmp_path) -> None:
    database_path = tmp_path / "cache.sqlite3"
    creator = SQLiteRepository(database_path)
    created = _create_run(creator)
    first_worker = SQLiteRepository(database_path)
    second_worker = SQLiteRepository(database_path)
    barrier = Barrier(2)

    def claim(repository: SQLiteRepository, owner: str) -> Csi300CacheRefreshItem | None:
        barrier.wait(timeout=5)
        return repository.claim_next_csi300_cache_refresh_item(
            created.run_id,
            owner,
            datetime(2026, 7, 28, 9, 10),
            45,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first_future = executor.submit(claim, first_worker, "worker-a")
        second_future = executor.submit(claim, second_worker, "worker-b")
        claimed = [first_future.result(timeout=10), second_future.result(timeout=10)]

    assert all(item is not None for item in claimed)
    assert len({item.ts_code for item in claimed if item is not None}) == 2
    assert {item.lease_owner for item in claimed if item is not None} == {
        "worker-a",
        "worker-b",
    }


def test_finishes_partial_item_and_updates_fixed_domain_states_and_counters(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    created = _create_run(repository)
    repository.claim_next_csi300_cache_refresh_item(
        created.run_id, "worker-a", datetime(2026, 7, 28, 9, 10), 45
    )
    completed_at = datetime(2026, 7, 28, 9, 11)
    states = {
        "daily": "succeeded",
        "financial": "failed",
        "industry": "skipped",
        "valuation": "failed",
        "risk": "succeeded",
    }

    item = repository.finish_csi300_cache_refresh_item(
        created.run_id,
        "600000.SH",
        "partial",
        states,
        True,
        "provider_unavailable",
        completed_at,
    )

    assert item.status == "partial"
    assert item.daily_state == "succeeded"
    assert item.financial_state == "failed"
    assert item.industry_state == "skipped"
    assert item.valuation_state == "failed"
    assert item.risk_state == "succeeded"
    assert item.scorecard_recalculated is True
    assert item.error_code == "provider_unavailable"
    assert item.lease_owner is None
    run = repository.get_csi300_cache_refresh_run(created.run_id)
    assert run is not None
    assert run.partial_count == 1
    assert run.succeeded_count == 0

    with pytest.raises(ValueError, match="domain states"):
        repository.finish_csi300_cache_refresh_item(
            created.run_id,
            "600001.SH",
            "failed",
            {**states, "secret_header": "Bearer token"},
            False,
            "provider_unavailable",
            completed_at,
        )


def test_stop_prevents_new_claims_without_discarding_completed_work(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    created = _create_run(repository)
    claimed = repository.claim_next_csi300_cache_refresh_item(
        created.run_id, "worker-a", datetime(2026, 7, 28, 9, 10), 45
    )
    assert claimed is not None
    repository.finish_csi300_cache_refresh_item(
        created.run_id,
        claimed.ts_code,
        "succeeded",
        _successful_domain_states(),
        True,
        None,
        datetime(2026, 7, 28, 9, 11),
    )

    stopped = repository.request_stop_csi300_cache_refresh_run(
        created.run_id, datetime(2026, 7, 28, 9, 12)
    )

    assert stopped.status == "stopped"
    assert stopped.succeeded_count == 1
    assert repository.claim_next_csi300_cache_refresh_item(
        created.run_id, "worker-b", datetime(2026, 7, 28, 9, 13), 45
    ) is None


def test_resume_rejects_live_item_lease_without_mutating_any_running_item(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    created = _create_run(repository)
    base = datetime(2026, 7, 28, 9, 0)
    first = repository.claim_next_csi300_cache_refresh_item(
        created.run_id, "worker-old", base, 10
    )
    second = repository.claim_next_csi300_cache_refresh_item(
        created.run_id, "worker-live", base + timedelta(seconds=20), 120
    )
    assert first is not None and second is not None
    repository.request_stop_csi300_cache_refresh_run(
        created.run_id, base + timedelta(seconds=25)
    )

    with pytest.raises(Csi300CacheRefreshLeaseActiveError):
        repository.resume_csi300_cache_refresh_run(
            created.run_id,
            base + timedelta(seconds=30),
            base + timedelta(seconds=30),
        )
    by_code = {
        item.ts_code: item
        for item in repository.list_csi300_cache_refresh_items(created.run_id)
    }

    assert by_code[first.ts_code].status == "running"
    assert by_code[first.ts_code].lease_owner == "worker-old"
    assert by_code[second.ts_code].status == "running"
    assert by_code[second.ts_code].lease_owner == "worker-live"


def test_resume_requeues_all_running_items_when_every_lease_is_stale(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    created = _create_run(repository)
    base = datetime(2026, 7, 28, 9, 0)
    first = repository.claim_next_csi300_cache_refresh_item(
        created.run_id, "worker-old-a", base, 10,
    )
    second = repository.claim_next_csi300_cache_refresh_item(
        created.run_id, "worker-old-b", base + timedelta(seconds=1), 10,
    )
    assert first is not None and second is not None

    resumed = repository.resume_csi300_cache_refresh_run(
        created.run_id,
        base + timedelta(seconds=30),
        base + timedelta(seconds=30),
    )
    by_code = {
        item.ts_code: item
        for item in repository.list_csi300_cache_refresh_items(created.run_id)
    }

    assert resumed.status == "queued"
    assert by_code[first.ts_code].status == "pending"
    assert by_code[first.ts_code].lease_owner is None
    assert by_code[second.ts_code].status == "pending"
    assert by_code[second.ts_code].lease_owner is None


def test_complete_uses_completed_only_for_fully_finished_successful_run(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    incomplete = _create_run(repository, run_id="incomplete")

    partial = repository.complete_csi300_cache_refresh_run(
        incomplete.run_id, datetime(2026, 7, 28, 12, 0)
    )

    assert partial.status == "partial"
    assert partial.error_code == "unfinished_items"

    completed_repository = SQLiteRepository(tmp_path / "completed.sqlite3")
    completed = _create_run(completed_repository, run_id="completed")
    for _ in range(300):
        item = completed_repository.claim_next_csi300_cache_refresh_item(
            completed.run_id, "worker-a", datetime(2026, 7, 28, 10, 0), 60
        )
        assert item is not None
        completed_repository.finish_csi300_cache_refresh_item(
            completed.run_id,
            item.ts_code,
            "succeeded",
            _successful_domain_states(),
            True,
            None,
            datetime(2026, 7, 28, 10, 1),
        )
    final = completed_repository.complete_csi300_cache_refresh_run(
        completed.run_id, datetime(2026, 7, 28, 12, 0)
    )

    assert final.status == "completed"
    assert final.succeeded_count == 300
    assert final.completed_at == datetime(2026, 7, 28, 12, 0)
    with pytest.raises(ValueError, match="completed run"):
        completed_repository.resume_csi300_cache_refresh_run(
            completed.run_id,
            datetime(2026, 7, 28, 12, 1),
            datetime(2026, 7, 28, 12, 1),
        )


def test_read_only_legacy_database_returns_safe_empty_ledger_reads(tmp_path) -> None:
    database_path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.execute("CREATE TABLE legacy_marker (id INTEGER PRIMARY KEY)")

    repository = SQLiteRepository(database_path, read_only=True)

    assert repository.get_csi300_cache_refresh_run("missing") is None
    assert repository.get_latest_csi300_cache_refresh_run() is None
    assert repository.list_csi300_cache_refresh_items("missing") == []


def test_writable_database_migrates_existing_refresh_run_table_with_total_count(tmp_path) -> None:
    database_path = tmp_path / "pre-total-count.sqlite3"
    created_at = datetime(2026, 7, 27, 9, 0).isoformat()
    with sqlite3.connect(database_path) as connection:
        connection.execute(
            """CREATE TABLE csi300_cache_refresh_runs (
                run_id TEXT PRIMARY KEY,
                universe_source_id TEXT NOT NULL,
                universe_snapshot_hash TEXT NOT NULL,
                member_count INTEGER NOT NULL,
                status TEXT NOT NULL,
                succeeded_count INTEGER NOT NULL DEFAULT 0,
                partial_count INTEGER NOT NULL DEFAULT 0,
                failed_count INTEGER NOT NULL DEFAULT 0,
                skipped_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT,
                updated_at TEXT NOT NULL,
                lease_owner TEXT,
                lease_expires_at TEXT,
                error_code TEXT
            )"""
        )
        connection.execute(
            """INSERT INTO csi300_cache_refresh_runs (
                run_id, universe_source_id, universe_snapshot_hash, member_count, status,
                created_at, updated_at
            ) VALUES ('legacy-run', ?, ?, 300, 'stopped', ?, ?)""",
            (SOURCE_ID, SNAPSHOT_HASH, created_at, created_at),
        )

    repository = SQLiteRepository(database_path)
    migrated = repository.get_csi300_cache_refresh_run("legacy-run")

    assert migrated is not None
    assert migrated.member_count == 300
    assert migrated.total_count == 300
    with sqlite3.connect(database_path) as connection:
        columns = {
            row[1]: row
            for row in connection.execute(
                "PRAGMA table_info(csi300_cache_refresh_runs)"
            ).fetchall()
        }
    assert columns["total_count"][3] == 1


def test_rejects_unsafe_ledger_identifiers_before_persisting_them(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    unsafe_source_id = "Authorization: Bearer sk-secret"
    members = [
        item.model_copy(update={"source_id": unsafe_source_id})
        for item in _members()
    ]

    with pytest.raises(ValueError, match="safe identifier"):
        repository.create_csi300_cache_refresh_run(
            "refresh-run-unsafe",
            members,
            unsafe_source_id,
            SNAPSHOT_HASH,
            datetime(2026, 7, 28, 9, 0),
        )

    assert repository.get_latest_csi300_cache_refresh_run() is None
