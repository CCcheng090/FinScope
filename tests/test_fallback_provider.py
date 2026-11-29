from __future__ import annotations

from datetime import datetime

import pytest

from finscope.data import DailyBar, FallbackMarketDataError, FallbackMarketProvider, Security
from finscope.models import SourceReference


class Provider:
    def __init__(self, prefix: str, *, fail: bool = False, empty: bool = False) -> None:
        self.prefix, self.fail, self.empty = prefix, fail, empty
        self.daily_calls = 0
        self.security = Security(ts_code="000001.SZ", name="平安银行")
        self.source = SourceReference(
            source_id=f"{prefix}-daily-000001.SZ-20260721", source_type="market",
            title=f"{prefix} daily", published_at=datetime(2026, 7, 21), excerpt="test",
        )

    def list_securities(self):
        if self.fail:
            raise RuntimeError("request failed")
        return [self.security]

    def get_daily_bars(self, ts_code, *, limit=None):
        self.daily_calls += 1
        if self.fail:
            raise RuntimeError("request failed")
        if self.empty:
            return []
        return [DailyBar(
            ts_code=ts_code, traded_at=datetime(2026, 7, 21), open=10, high=11,
            low=9, close=10.5, volume=100, source_id=self.source.source_id,
        )]

    def get_sources(self, source_ids=None):
        if source_ids is None or source_ids == [self.source.source_id]:
            return [self.source]
        raise KeyError(source_ids)


def test_fallback_uses_primary_without_calling_backup() -> None:
    primary, backup = Provider("tushare"), Provider("akshare")
    provider = FallbackMarketProvider(primary, backup)

    bars = provider.get_daily_bars("000001.SZ")

    assert bars[0].source_id.startswith("tushare-")
    assert primary.daily_calls == 1
    assert backup.daily_calls == 0
    assert provider.source_for("000001.SZ") == "Tushare"


def test_fallback_uses_akshare_after_primary_failure_or_empty_data() -> None:
    primary, backup = Provider("tushare", empty=True), Provider("akshare")
    provider = FallbackMarketProvider(primary, backup)

    bars = provider.get_daily_bars("000001.SZ")

    assert bars[0].source_id.startswith("akshare-")
    assert primary.daily_calls == backup.daily_calls == 1
    assert provider.get_sources([bars[0].source_id])[0].title == "akshare daily"
    assert provider.source_for("000001.SZ") == "AKShare"


def test_fallback_raises_safe_error_when_both_sources_fail() -> None:
    with pytest.raises(FallbackMarketDataError, match="both unavailable"):
        FallbackMarketProvider(Provider("tushare", fail=True), Provider("akshare", fail=True)).get_daily_bars("000001.SZ")
