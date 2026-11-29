from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import sqlite3

import pytest

from finscope.storage import SQLiteRepository


def test_scan_ledger_claims_one_same_key_and_records_success(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "ledger.sqlite3")
    now = datetime(2026, 7, 25, 18, 0)

    claimed = repository.claim_scheduled_scan(
        scope="hs300", style="balanced", trading_date="2026-07-25", now=now,
    )
    assert claimed is not None
    assert claimed.status == "running"
    assert claimed.attempt_count == 1
    assert repository.claim_scheduled_scan(
        scope="hs300", style="balanced", trading_date="2026-07-25", now=now,
    ) is None

    completed = repository.finish_scheduled_scan(
        claimed.run_id,
        status="succeeded",
        scanned_count=300,
        candidate_count=8,
        notification_count=2,
        now=now + timedelta(minutes=3),
    )
    assert completed.status == "succeeded"
    assert completed.completed_at == now + timedelta(minutes=3)
    assert (completed.scanned_count, completed.candidate_count, completed.notification_count) == (300, 8, 2)
    assert repository.claim_scheduled_scan(
        scope="hs300", style="balanced", trading_date="2026-07-25", now=now,
    ) is None
    assert repository.latest_scheduled_scan_run() == completed
    assert repository.list_scheduled_scan_runs(scope="hs300") == [completed]


def test_scan_ledger_allows_only_explicit_stale_retry_and_records_terminal_states(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "ledger.sqlite3")
    started = datetime(2026, 7, 25, 18, 0)
    first = repository.claim_scheduled_scan(
        scope="watchlist", style="conservative", trading_date="2026-07-25", now=started,
    )
    assert first is not None
    assert repository.claim_scheduled_scan(
        scope="watchlist", style="conservative", trading_date="2026-07-25",
        now=started + timedelta(hours=1),
    ) is None

    retried = repository.claim_scheduled_scan(
        scope="watchlist", style="conservative", trading_date="2026-07-25",
        now=started + timedelta(hours=1), retry_stale_after=timedelta(minutes=30),
    )
    assert retried is not None
    assert retried.run_id != first.run_id
    assert retried.attempt_count == 2
    with pytest.raises(KeyError, match="unknown or superseded"):
        repository.finish_scheduled_scan(first.run_id, status="failed", error_code="provider_failed")

    failed = repository.finish_scheduled_scan(
        retried.run_id, status="failed", error_code="provider_failed", now=started + timedelta(hours=1, minutes=1),
    )
    assert failed.status == "failed"
    assert failed.error_code == "provider_failed"

    second = repository.claim_scheduled_scan(
        scope="watchlist", style="aggressive", trading_date="2026-07-25", now=started,
    )
    assert second is not None
    skipped = repository.finish_scheduled_scan(second.run_id, status="skipped", now=started)
    assert skipped.status == "skipped"
    assert skipped.error_code is None


def test_failed_terminal_can_only_be_explicitly_retried_with_a_fenced_run_id(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "failed-retry.sqlite3")
    now = datetime(2026, 7, 25, 18, 0)
    first = repository.claim_scheduled_scan(
        scope=" Watchlist_Cache ", style=" Balanced ", trading_date=" 2026-07-25 ", now=now,
    )
    assert first is not None
    failed = repository.finish_scheduled_scan(first.run_id, status="failed", error_code="cache_scan_failed")
    assert repository.claim_scheduled_scan(
        scope="watchlist_cache", style="balanced", trading_date="2026-07-25", now=now,
    ) is None

    retried = repository.claim_scheduled_scan(
        scope="watchlist_cache", style="balanced", trading_date="2026-07-25",
        retry_failed=True, now=now + timedelta(minutes=1),
    )
    assert retried is not None
    assert retried.run_id != failed.run_id
    assert retried.attempt_count == 2


def test_scan_ledger_concurrent_same_key_has_exactly_one_claim(tmp_path) -> None:
    path = tmp_path / "ledger.sqlite3"
    SQLiteRepository(path)

    def claim_once() -> str | None:
        claimed = SQLiteRepository(path).claim_scheduled_scan(
            scope="hs300", style="balanced", trading_date="2026-07-25",
        )
        return claimed.run_id if claimed else None

    with ThreadPoolExecutor(max_workers=2) as executor:
        run_ids = list(executor.map(lambda _: claim_once(), range(2)))

    assert sum(run_id is not None for run_id in run_ids) == 1


def test_notification_dedupe_is_idempotent_but_legacy_rows_remain_independent(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "ledger.sqlite3")
    dedupe_keys = (
        "candidate:000001.SZ:2026-07-25",
        "rating:000001.SZ:strong:2026-07-25",
        "hard-risk:000001.SZ:st:2026-07-25",
    )
    for index, key in enumerate(dedupe_keys):
        first = repository.add_notification(
            ts_code="000001.SZ", category="candidate", title=f"first-{index}", body="first", dedupe_key=key,
        )
        duplicate = repository.add_notification(
            ts_code="000001.SZ", category="candidate", title=f"second-{index}", body="second", dedupe_key=key,
        )
        assert first.created is True
        assert duplicate.created is False
        assert duplicate.notification_id == first.notification_id
        assert duplicate.title == first.title
        assert duplicate.dedupe_key == key

    legacy_one = repository.add_notification(
        ts_code="000001.SZ", category="legacy", title="one", body="one",
    )
    legacy_two = repository.add_notification(
        ts_code="000001.SZ", category="legacy", title="two", body="two",
    )
    assert legacy_one.created is True
    assert legacy_two.created is True
    assert legacy_one.notification_id != legacy_two.notification_id
    assert len(repository.list_notifications()) == 5


def test_notification_dedupe_migrates_legacy_database_without_losing_rows(tmp_path) -> None:
    path = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(path)
    connection.execute(
        """CREATE TABLE notifications (
            notification_id TEXT PRIMARY KEY, ts_code TEXT NOT NULL, category TEXT NOT NULL,
            title TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL, read_at TEXT
        )"""
    )
    connection.execute(
        "INSERT INTO notifications VALUES ('legacy', '000001.SZ', 'old', 'old', 'old', '2026-07-25T18:00:00', NULL)"
    )
    connection.commit()
    connection.close()

    repository = SQLiteRepository(path)
    assert repository.list_notifications()[0].notification_id == "legacy"
    created = repository.add_notification(
        ts_code="000001.SZ", category="candidate", title="new", body="new", dedupe_key="candidate:legacy",
    )
    assert created.created is True
