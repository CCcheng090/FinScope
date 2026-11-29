from datetime import datetime

from finscope.data.models import DailyBar, Security
from finscope.models import SourceReference
from finscope.services import SyncService
from finscope.storage import SQLiteRepository


class FakeProvider:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.security = Security(ts_code="000001.SZ", name="平安银行")
        self.source = SourceReference(
            source_id="market-000001-20260720",
            source_type="market",
            title="000001.SZ 日线行情",
            published_at=datetime(2026, 7, 20, 15, 0),
            excerpt="fake source",
        )
        self.bars = [
            DailyBar(
                ts_code="000001.SZ",
                traded_at=datetime(2026, 7, 18, 15, 0),
                open=10.0,
                high=10.5,
                low=9.9,
                close=10.3,
                volume=100.0,
                source_id=self.source.source_id,
            ),
            DailyBar(
                ts_code="000001.SZ",
                traded_at=datetime(2026, 7, 20, 15, 0),
                open=10.3,
                high=11.2,
                low=10.2,
                close=11.0,
                volume=300.0,
                source_id=self.source.source_id,
            ),
        ]

    def list_securities(self):
        if self.fail:
            raise RuntimeError("token=do-not-persist-this-secret")
        return [self.security]

    def get_daily_bars(self, ts_code, *, limit=None):
        assert ts_code == self.security.ts_code
        return self.bars[-limit:] if limit else list(self.bars)

    def get_sources(self, source_ids=None):
        assert source_ids == [self.source.source_id]
        return [self.source]


def test_sync_service_filters_dates_and_populates_cache(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    result = SyncService(FakeProvider(), repository).sync(
        ["000001.SZ"], start_date="2026-07-20", end_date="2026-07-20"
    )

    assert result.run.status == "succeeded"
    assert (result.securities_written, result.bars_written, result.sources_written) == (1, 1, 1)
    assert [bar.traded_at.day for bar in repository.get_daily_bars("000001.SZ")] == [20]


def test_sync_service_records_safe_failure_without_provider_exception(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    result = SyncService(FakeProvider(fail=True), repository).sync(["000001.SZ"])

    assert result.run.status == "failed"
    assert result.run.error_code == "provider_request_failed"
    assert "secret" not in str(result.run).lower()


def test_sync_service_uses_locally_supplied_securities_without_listing_provider(tmp_path) -> None:
    class DailyOnlyProvider(FakeProvider):
        def list_securities(self):
            raise RuntimeError("token=must-not-be-disclosed")

    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    local_security = Security(ts_code="000001.SZ", name="本地自选平安银行")
    result = SyncService(DailyOnlyProvider(), repository).sync(
        securities=[local_security], start_date="2026-07-20", end_date="2026-07-20"
    )

    assert result.run.status == "succeeded"
    assert result.securities_written == 1
    assert repository.list_securities() == [local_security]


def test_sync_service_fails_without_persisting_when_any_selected_symbol_has_no_bars(tmp_path) -> None:
    class PartiallyEmptyProvider(FakeProvider):
        def __init__(self) -> None:
            super().__init__()
            self.empty_security = Security(ts_code="600519.SH", name="贵州茅台")

        def get_daily_bars(self, ts_code, *, limit=None):
            if ts_code == self.empty_security.ts_code:
                return []
            return super().get_daily_bars(ts_code, limit=limit)

    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    provider = PartiallyEmptyProvider()
    result = SyncService(provider, repository).sync(
        securities=[provider.security, provider.empty_security],
        start_date="2026-07-20",
        end_date="2026-07-20",
    )

    assert result.run.status == "failed"
    assert result.run.error_code == "provider_data_unavailable"
    assert result.securities_written == 0
    assert result.sources_written == 0
    assert result.bars_written == 0
    assert repository.list_securities() == []
    assert repository.count_daily_bars() == 0
