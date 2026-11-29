from datetime import datetime

import pytest

from finscope.data.models import DailyBar, Security
from finscope.models import SourceReference
from finscope.storage import SQLiteRepository


def _source() -> SourceReference:
    return SourceReference(
        source_id="market-000001-20260720",
        source_type="market",
        title="000001.SZ 2026-07-20 日线行情",
        published_at=datetime(2026, 7, 20, 15, 0),
        excerpt="测试行情来源",
    )


def _bar(close: float = 11.1) -> DailyBar:
    return DailyBar(
        ts_code="000001.SZ",
        traded_at=datetime(2026, 7, 20, 15, 0),
        open=10.5,
        high=11.2,
        low=10.4,
        close=close,
        volume=1000.0,
        source_id="market-000001-20260720",
    )


def test_repository_upserts_and_reads_provider_records(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    security = Security(ts_code="000001.SZ", name="平安银行")

    assert repository.upsert_securities([security]) == 1
    assert repository.upsert_sources([_source()]) == 1
    assert repository.upsert_daily_bars([_bar()]) == 1
    assert repository.upsert_daily_bars([_bar(close=11.0)]) == 1

    assert repository.list_securities() == [security]
    bars = repository.get_daily_bars("000001.SZ")
    assert len(bars) == 1
    assert bars[0].close == 11.0
    assert repository.get_sources([bars[0].source_id])[0].source_id == bars[0].source_id


def test_repository_rejects_unknown_records_and_invalid_limit(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")

    with pytest.raises(KeyError, match="unknown security"):
        repository.get_daily_bars("000001.SZ")
    with pytest.raises(ValueError, match="positive integer"):
        repository.get_daily_bars("000001.SZ", limit=0)


def test_repository_records_sync_run_without_error_details(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    run = repository.start_sync_run(
        symbols=["000001.SZ"],
        start_date="2026-07-01",
        end_date="2026-07-20",
        provider_name="FakeProvider",
    )
    completed = repository.finish_sync_run(run.run_id, error_code="provider_request_failed")

    assert completed.status == "failed"
    assert completed.error_code == "provider_request_failed"
    assert completed.completed_at is not None


def test_repository_reports_cached_record_count_and_latest_time(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    security = Security(ts_code="000001.SZ", name="平安银行")
    source = _source()
    older = _bar()
    newer = older.model_copy(update={"traded_at": datetime(2026, 7, 21, 15, 0)})
    repository.upsert_securities([security])
    repository.upsert_sources([source])
    repository.upsert_daily_bars([older, newer])

    assert repository.count_daily_bars() == 2
    assert repository.latest_data_time() == newer.traded_at
