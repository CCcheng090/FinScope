from __future__ import annotations

import pandas as pd
import pytest

from finscope.data import (
    DataProvider,
    Security,
    TushareCredentialError,
    TushareDataError,
    TushareProvider,
)


class FakeClient:
    def __init__(self) -> None:
        self.stock_basic_calls: list[dict[str, object]] = []
        self.daily_calls: list[dict[str, object]] = []

    def stock_basic(self, **kwargs: object) -> pd.DataFrame:
        self.stock_basic_calls.append(kwargs)
        return pd.DataFrame(
            [
                {"ts_code": "600519.SH", "name": "贵州茅台"},
                {"ts_code": "000001.SZ", "name": "平安银行"},
            ]
        )

    def daily(self, **kwargs: object) -> pd.DataFrame:
        self.daily_calls.append(kwargs)
        # Tushare commonly returns newest rows first.
        return pd.DataFrame(
            [
                {"ts_code": "000001.SZ", "trade_date": "20260720", "open": 11.2, "high": 11.9, "low": 11.1, "close": 11.8, "vol": 200000.25},
                {"ts_code": "000001.SZ", "trade_date": "20260719", "open": 10.8, "high": 11.3, "low": 10.7, "close": 11.2, "vol": 150000},
            ]
        )


def test_provider_maps_stock_basic_and_respects_watchlist_order() -> None:
    client = FakeClient()
    provider = TushareProvider(
        client=client, watchlist=["000001.SZ"], start_date="20260701", end_date="20260720"
    )

    assert isinstance(provider, DataProvider)
    assert provider.start_date == "20260701"
    assert provider.end_date == "20260720"
    assert provider.list_securities()[0].model_dump() == {
        "ts_code": "000001.SZ", "name": "平安银行"
    }
    assert client.stock_basic_calls == [
        {"exchange": "", "list_status": "L", "fields": "ts_code,name"}
    ]


def test_provider_uses_locally_named_watchlist_without_calling_stock_basic() -> None:
    class DailyOnlyClient(FakeClient):
        def stock_basic(self, **_: object) -> pd.DataFrame:
            raise AssertionError("stock_basic must not be called for local securities")

    client = DailyOnlyClient()
    provider = TushareProvider(
        client=client,
        watchlist=[Security(ts_code="000001.SZ", name="平安银行")],
        end_date="20260720",
    )

    assert provider.list_securities() == [Security(ts_code="000001.SZ", name="平安银行")]
    provider.get_daily_bars("000001.SZ")
    assert client.stock_basic_calls == []
    assert client.daily_calls[0]["start_date"] == "20260521"
    assert client.daily_calls[0]["end_date"] == "20260720"


def test_provider_maps_daily_orders_bars_and_tracks_sources() -> None:
    client = FakeClient()
    provider = TushareProvider(
        client=client, watchlist=["000001.SZ"], start_date="20260719", end_date="20260720"
    )

    bars = provider.get_daily_bars("000001.SZ", limit=1)

    assert [bar.traded_at.strftime("%Y%m%d") for bar in bars] == ["20260720"]
    assert bars[0].volume == 200_000.25
    assert client.daily_calls == [
        {
            "ts_code": "000001.SZ",
            "fields": "ts_code,trade_date,open,high,low,close,vol",
            "start_date": "20260719",
            "end_date": "20260720",
        }
    ]
    sources = provider.get_sources([bars[0].source_id])
    assert sources[0].source_type == "market"
    assert "Tushare 日线行情" in sources[0].title
    assert "收盘 11.8" in sources[0].excerpt
    assert "成交量 200,000.25 手。" in sources[0].excerpt
    assert "e+" not in sources[0].excerpt.lower()


def test_provider_converts_api_errors_without_echoing_sensitive_text() -> None:
    class FailingClient:
        def daily(self, **_: object) -> pd.DataFrame:
            raise RuntimeError("token=definitely-not-for-users")

    provider = TushareProvider(client=FailingClient())

    with pytest.raises(TushareDataError) as error:
        provider.get_daily_bars("000001.SZ")
    assert "definitely-not-for-users" not in str(error.value)
    assert "request failed" in str(error.value)


def test_provider_rejects_missing_credentials_and_invalid_dates() -> None:
    with pytest.raises(TushareCredentialError, match="token is required"):
        TushareProvider()
    with pytest.raises(ValueError, match="YYYYMMDD"):
        TushareProvider(client=FakeClient(), start_date="2026-07-20")
    with pytest.raises(ValueError, match="start_date"):
        TushareProvider(client=FakeClient(), start_date="20260721", end_date="20260720")
    with pytest.raises(ValueError, match="at least 60"):
        TushareProvider(client=FakeClient(), lookback_days=59)
