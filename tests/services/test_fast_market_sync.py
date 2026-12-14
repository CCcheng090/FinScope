"""TDD tests for fast full-market cross-sectional sync and startup warmup."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

from finscope.config import Settings
from finscope.services.fast_market_sync import (
    FastMarketSyncService,
    MarketBatchClients,
    WarmupCoordinator,
)
from finscope.storage import SQLiteRepository
from finscope.watchlist import WatchlistEntry


class _FakeTushareClient:
    """Offline fake Tushare client tracking exact API call counts."""

    def __init__(self, codes: list[tuple[str, str, str]], trading_days: list[str]) -> None:
        self.codes = codes
        self.trading_days = trading_days
        self.calls: dict[str, int] = {}

    def _hit(self, name: str) -> None:
        self.calls[name] = self.calls.get(name, 0) + 1

    def stock_basic(self, **_kwargs) -> pd.DataFrame:
        self._hit("stock_basic")
        return pd.DataFrame([
            {"ts_code": code, "name": name, "industry": industry}
            for code, name, industry in self.codes
        ])

    def trade_cal(self, **_kwargs) -> pd.DataFrame:
        self._hit("trade_cal")
        return pd.DataFrame([
            {"cal_date": day, "is_open": 1}
            for day in self.trading_days
        ])

    def daily(self, *, trade_date: str, **_kwargs) -> pd.DataFrame:
        self._hit("daily")
        day_index = self.trading_days.index(trade_date) if trade_date in self.trading_days else 0
        rows = []
        for idx, (code, _name, _ind) in enumerate(self.codes):
            base = 20.0 + idx * 2.0 + day_index * 0.25
            rows.append({
                "ts_code": code,
                "trade_date": trade_date,
                "open": base - 0.2,
                "high": base + 0.5,
                "low": base - 0.4,
                "close": base,
                "vol": 10000.0 + idx * 500.0 + day_index * 50.0,
                "amount": (10000.0 + idx * 500.0) * base,
                "pct_chg": 1.2 + (idx % 5) * 0.5,
            })
        return pd.DataFrame(rows)

    def daily_basic(self, *, trade_date: str, **_kwargs) -> pd.DataFrame:
        self._hit("daily_basic")
        return pd.DataFrame([
            {
                "ts_code": code,
                "trade_date": trade_date,
                "pe_ttm": 12.0 + idx * 1.5,
                "pb": 1.5 + idx * 0.2,
                "turnover_rate": 1.0 + (idx % 4) * 0.6,
            }
            for idx, (code, _name, _ind) in enumerate(self.codes)
        ])


class _FakeAKShare:
    """Offline fake AKShare batch endpoints."""

    def __init__(self, codes: list[tuple[str, str, str]], *, forecast_date: str) -> None:
        self.codes = codes
        self.forecast_date = forecast_date
        self.calls: dict[str, int] = {}

    def _hit(self, name: str) -> None:
        self.calls[name] = self.calls.get(name, 0) + 1

    def stock_zh_a_spot_em(self) -> pd.DataFrame:
        self._hit("stock_zh_a_spot_em")
        return pd.DataFrame([
            {
                "代码": code.split(".")[0],
                "名称": name,
                "最新价": 25.0 + idx,
                "涨跌幅": 5.0 - idx * 0.2,
                "成交量": 20000.0 + idx * 100,
                "成交额": 9e8 - idx * 1e7,
                "换手率": 2.5 + idx * 0.1,
                "市盈率-动态": 15.0 + idx,
                "市净率": 2.0 + idx * 0.1,
            }
            for idx, (code, name, _ind) in enumerate(self.codes)
        ])

    def stock_hot_rank_em(self) -> pd.DataFrame:
        self._hit("stock_hot_rank_em")
        top = self.codes[:5]
        return pd.DataFrame([
            {
                "当前排名": idx + 1,
                "代码": ("SH" if code.endswith(".SH") else "SZ") + code.split(".")[0],
                "股票名称": name,
                "最新价": 25.0 + idx,
                "涨跌幅": 3.5 + idx * 0.4,
            }
            for idx, (code, name, _ind) in enumerate(top)
        ])

    def stock_yjyg_em(self, *, date: str) -> pd.DataFrame:
        self._hit("stock_yjyg_em")
        # Trigger earnings warning for the ST stock and positive for first stock
        return pd.DataFrame([
            {
                "股票代码": self.codes[0][0].split(".")[0],
                "业绩变动": "预计净利润大幅增长80%",
                "预告类型": "预增",
                "业绩变动原因": "订单放量",
                "公告日期": self.forecast_date,
            },
            {
                "股票代码": self.codes[-1][0].split(".")[0],
                "业绩变动": "预计2026年业绩预亏",
                "预告类型": "首亏",
                "业绩变动原因": "主业下滑",
                "公告日期": self.forecast_date,
            },
        ])

    def stock_yjbb_em(self, *, date: str) -> pd.DataFrame:
        self._hit("stock_yjbb_em")
        return pd.DataFrame([
            {
                "股票代码": code.split(".")[0],
                "营业总收入-同比增长": 18.5,
                "净利润-同比增长": 22.0,
                "净资产收益率": 15.2,
                "每股经营现金流量": 1.35,
                "最新公告日期": self.forecast_date,
            }
            for code, _name, _ind in self.codes
        ])

    def stock_zcfz_em(self, *, date: str) -> pd.DataFrame:
        self._hit("stock_zcfz_em")
        return pd.DataFrame([
            {
                "股票代码": code.split(".")[0],
                "资产负债率": 42.0,
            }
            for code, _name, _ind in self.codes
        ])


def _sample_universe() -> list[tuple[str, str, str]]:
    # 12 stocks in the same industry (>= 10 peers for exact industry valuation percentile!) + 1 ST stock
    items = [
        (f"6000{i:02d}.SH", f"龙头科技{i}", "半导体")
        for i in range(1, 13)
    ]
    items.append(("002759.SZ", "ST天际", "化工"))
    return items


def _recent_trading_days(as_of: date, count: int) -> list[str]:
    days: list[str] = []
    cursor = as_of
    while len(days) < count:
        if cursor.weekday() < 5:
            days.append(cursor.strftime("%Y%m%d"))
        cursor -= timedelta(days=1)
    days.reverse()
    return days


def test_fast_market_sync_uses_single_cross_sectional_calls_and_scores_all_stocks(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "fast.sqlite3")
    repo.upsert_watchlist_entry(WatchlistEntry(ts_code="600001.SH", name="龙头科技1", enabled=True))
    now = datetime(2026, 12, 8, 16, 0)
    universe = _sample_universe()
    trading_days = _recent_trading_days(now.date(), 65)
    tushare_client = _FakeTushareClient(universe, trading_days)
    akshare_client = _FakeAKShare(universe, forecast_date="2026-12-05")

    stages_seen: list[str] = []
    service = FastMarketSyncService(
        repo,
        Settings(database_path=tmp_path / "fast.sqlite3", tushare_token="tok"),
        clients=MarketBatchClients(
            tushare_client=tushare_client,
            akshare_module=akshare_client,
            cold_start_trading_days=65,
            max_daily_workers=3,
        ),
        now=lambda: now,
    )

    summary = service.run(on_progress=lambda status: stages_seen.append(status.stage))

    # Cross-sectional efficiency check: each universe endpoint called at most ONCE!
    assert tushare_client.calls["stock_basic"] == 1
    assert tushare_client.calls["daily_basic"] == 1
    assert akshare_client.calls["stock_zh_a_spot_em"] == 1
    assert akshare_client.calls["stock_hot_rank_em"] == 1
    assert akshare_client.calls["stock_yjyg_em"] == 1
    assert akshare_client.calls["stock_yjbb_em"] == 1
    assert akshare_client.calls["stock_zcfz_em"] == 1
    assert summary.total_count == 13
    assert summary.scored_count == 13
    assert "directory_and_spot" in stages_seen
    assert "scoring" in stages_seen

    # Materialized screener contains all 13 stocks with real scores & exact-industry valuation!
    page = repo.query_screener(scope="all", sort="score_desc", page=1, page_size=50)
    assert page.total == 13
    by_code = {row.ts_code: row for row in page.items}
    assert by_code["600001.SH"].in_watchlist is True
    assert by_code["600001.SH"].hot_rank == 1
    assert by_code["600001.SH"].score is not None and by_code["600001.SH"].score > 0
    assert by_code["600001.SH"].coverage_rate is not None and by_code["600001.SH"].coverage_rate >= 0.75
    assert by_code["002759.SZ"].hard_risk_triggered is True
    assert by_code["002759.SZ"].rating == "强烈看空"

    # Hot stocks strip populated across all 4 categories
    hot = repo.list_hot_stocks()
    assert len(hot["popularity"]) == 5
    assert hot["popularity"][0].ts_code == "600001.SH"
    assert len(hot["amount"]) > 0
    assert len(hot["gainers"]) > 0
    assert len(hot["high_score"]) > 0

    # Second run on same day skips already-fresh daily bars & financials!
    prev_daily_calls = tushare_client.calls["daily"]
    prev_yjbb_calls = akshare_client.calls["stock_yjbb_em"]
    service.run()
    assert tushare_client.calls["daily"] == prev_daily_calls
    assert akshare_client.calls["stock_yjbb_em"] == prev_yjbb_calls


def test_warmup_coordinator_runs_single_flight_and_exposes_status(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "coord.sqlite3")
    now = datetime(2026, 12, 8, 16, 0)
    universe = _sample_universe()
    trading_days = _recent_trading_days(now.date(), 65)
    tushare_client = _FakeTushareClient(universe, trading_days)
    akshare_client = _FakeAKShare(universe, forecast_date="2026-12-05")

    coordinator = WarmupCoordinator(
        repository_factory=lambda: repo,
        settings=Settings(database_path=tmp_path / "coord.sqlite3", tushare_token="tok"),
        clients_factory=lambda: MarketBatchClients(
            tushare_client=tushare_client,
            akshare_module=akshare_client,
            cold_start_trading_days=65,
            max_daily_workers=2,
        ),
        now=lambda: now,
    )

    status = coordinator.run_sync(force=True)
    assert status.state == "ready"
    assert status.progress_percent == 100
    assert status.total_count == 13
    assert status.scored_count == 13
    assert coordinator.status().state == "ready"
