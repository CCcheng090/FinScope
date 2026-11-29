from __future__ import annotations

import pandas as pd
import pytest

from finscope.data import AKShareDataError, AKShareProvider, Security


class FakeAKShare:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def stock_zh_a_hist(self, **kwargs: object) -> pd.DataFrame:
        self.calls.append(kwargs)
        return pd.DataFrame([
            {"日期": "2026-07-21", "开盘": 11.2, "最高": 11.9, "最低": 11.1, "收盘": 11.8, "成交量": 200000.25},
            {"日期": "2026-07-20", "开盘": 10.8, "最高": 11.3, "最低": 10.7, "收盘": 11.2, "成交量": 150000},
        ])


def test_akshare_maps_daily_data_and_keeps_lot_unit() -> None:
    client = FakeAKShare()
    provider = AKShareProvider(
        client=client,
        watchlist=[Security(ts_code="000001.SZ", name="平安银行")],
        start_date="20260701",
        end_date="20260721",
    )

    bars = provider.get_daily_bars("000001.SZ")

    assert [bar.traded_at.strftime("%Y%m%d") for bar in bars] == ["20260720", "20260721"]
    assert bars[-1].volume == 200000.25
    assert client.calls == [{
        "symbol": "000001", "period": "daily", "start_date": "20260701",
        "end_date": "20260721", "adjust": "",
    }]
    source = provider.get_sources([bars[-1].source_id])[0]
    assert source.source_id == "akshare-daily-000001.SZ-20260721"
    assert "AKShare 日线行情" in source.title
    assert "成交量 200,000.25 手。" in source.excerpt


def test_akshare_rejects_malformed_daily_response() -> None:
    class BrokenAKShare:
        def stock_zh_a_hist(self, **_: object) -> pd.DataFrame:
            return pd.DataFrame([{"日期": "2026-07-21", "收盘": 11.8}])

    with pytest.raises(AKShareDataError, match="missing required columns"):
        AKShareProvider(client=BrokenAKShare()).get_daily_bars("000001.SZ")
