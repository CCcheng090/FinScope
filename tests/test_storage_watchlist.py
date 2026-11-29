from datetime import datetime

import pytest

from finscope.storage import SQLiteRepository
from finscope.data import Security
from finscope.watchlist import WatchlistEntry


def _entry(**changes: object) -> WatchlistEntry:
    base = WatchlistEntry(
        ts_code="000001.SZ",
        name="平安银行",
        enabled=True,
        added_at=datetime(2026, 7, 20, 9, 30),
        notes="长期观察",
    )
    return base.model_copy(update=changes)


def test_watchlist_entry_can_be_created_updated_and_listed(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    created = repository.upsert_watchlist_entry(_entry())
    updated = repository.upsert_watchlist_entry(
        _entry(name="平安银行（更新）", enabled=False, notes="等待财报")
    )

    assert created.added_at == datetime(2026, 7, 20, 9, 30)
    assert updated.name == "平安银行（更新）"
    assert updated.enabled is False
    assert updated.notes == "等待财报"
    assert updated.added_at == created.added_at
    assert repository.list_watchlist_entries() == [updated]
    assert repository.list_watchlist_entries(enabled_only=True) == []


def test_watchlist_can_toggle_and_delete_without_removing_other_entries(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    repository.upsert_watchlist_entry(_entry())
    second = WatchlistEntry(ts_code="600519.SH", name="贵州茅台")
    repository.upsert_watchlist_entry(second)

    assert repository.set_watchlist_enabled("000001.SZ", enabled=False).enabled is False
    assert repository.set_watchlist_enabled("000001.SZ", enabled=True).enabled is True
    repository.delete_watchlist_entry("000001.SZ")

    assert repository.list_watchlist_entries() == [second]
    with pytest.raises(KeyError, match="unknown watchlist security"):
        repository.get_watchlist_entry("000001.SZ")
    with pytest.raises(KeyError, match="unknown watchlist security"):
        repository.delete_watchlist_entry("000001.SZ")


def test_security_directory_is_independent_from_daily_bar_cache(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    directory = [
        Security(ts_code="000001.SZ", name="平安银行"),
        Security(ts_code="600519.SH", name="贵州茅台"),
    ]

    assert repository.upsert_security_directory(directory) == 2
    assert repository.count_security_directory() == 2
    assert repository.list_security_directory() == directory
