"""Cached market-ranking API contracts.

The GET view must be SQLite-only.  AKShare is reached only by the explicit
POST refresh action, whose test supplies a deterministic local spot snapshot.
"""

from __future__ import annotations

import pandas as pd

from finscope.config import Settings
from finscope.services.actions import ActionService


def _spot_frame() -> pd.DataFrame:
    return pd.DataFrame([
        {"代码": "600000", "名称": "浦发银行", "最新价": 10.2, "涨跌幅": 2.5, "成交量": 1200.0, "成交额": 12000000.0},
        {"代码": "000001", "名称": "平安银行", "最新价": 11.3, "涨跌幅": -3.1, "成交量": 2500.0, "成交额": 31000000.0},
        {"代码": "600519", "名称": "贵州茅台", "最新价": 1450.0, "涨跌幅": 1.1, "成交量": 800.0, "成交额": 44000000.0},
    ])


def _no_industries(ts_codes: tuple[str, ...], _checked_at):
    return {ts_code: (None, None) for ts_code in ts_codes}


def test_market_rankings_are_cache_only_until_an_explicit_refresh(api_client, api_repository, tmp_path) -> None:
    initial = api_client.get("/api/v1/market-rankings")

    assert initial.status_code == 200
    assert initial.json()["data"] == {
        "state": "数据缺失", "source": "AKShare", "checked_at": None,
        "error_code": None, "items": {"gainers": [], "losers": [], "volume": [], "amount": []},
    }

    service = ActionService(
        api_repository,
        Settings(database_path=tmp_path / "unused.sqlite3"),
        market_spot_fetcher=_spot_frame,
        market_industries_fetcher=_no_industries,
    )
    api_client.app.state.action_service = service
    refreshed = api_client.post("/api/v1/market-rankings/refresh")

    assert refreshed.status_code == 200
    assert refreshed.json()["data"] == {
        "operation": "market_rankings_refresh", "status": "succeeded", "error_code": None,
        "details": {"source": "AKShare", "item_count": 12},
    }
    cached = api_client.get("/api/v1/market-rankings")
    assert cached.status_code == 200
    data = cached.json()["data"]
    assert data["state"] == "可用"
    assert data["source"] == "AKShare"
    assert data["checked_at"] is not None
    assert [item["name"] for item in data["items"]["gainers"]] == ["浦发银行", "贵州茅台", "平安银行"]
    assert [item["name"] for item in data["items"]["losers"]] == ["平安银行", "贵州茅台", "浦发银行"]
    assert data["items"]["amount"][0]["name"] == "贵州茅台"


def test_market_ranking_refresh_failure_keeps_the_last_cached_snapshot(api_client, api_repository, tmp_path) -> None:
    api_client.app.state.action_service = ActionService(
        api_repository,
        Settings(database_path=tmp_path / "unused.sqlite3"),
        market_spot_fetcher=_spot_frame,
        market_industries_fetcher=_no_industries,
    )
    assert api_client.post("/api/v1/market-rankings/refresh").status_code == 200

    def unavailable():
        raise RuntimeError("provider is unavailable")

    api_client.app.state.action_service = ActionService(
        api_repository,
        Settings(database_path=tmp_path / "unused.sqlite3"),
        market_spot_fetcher=unavailable,
        market_industries_fetcher=_no_industries,
    )
    failed = api_client.post("/api/v1/market-rankings/refresh")

    assert failed.status_code == 200
    assert failed.json()["data"]["status"] == "failed"
    assert failed.json()["data"]["error_code"] == "provider_request_failed"
    cached = api_client.get("/api/v1/market-rankings").json()["data"]
    assert cached["state"] == "来源不可用"
    assert cached["error_code"] == "provider_request_failed"
    assert cached["items"]["gainers"][0]["name"] == "浦发银行"


def test_market_rankings_fall_back_from_eastmoney_to_tencent_and_audit_the_actual_source(api_client, api_repository, tmp_path) -> None:
    def eastmoney_unavailable():
        raise ConnectionError("eastmoney is unavailable")

    def tencent_spot() -> pd.DataFrame:
        return pd.DataFrame([
            {"code": "sz000001", "name": "平安银行", "zxj": "11.30", "zdf": "-3.10", "volume": "2500", "turnover": "31000000"},
            {"code": "sh600519", "name": "贵州茅台", "zxj": "1450", "zdf": "1.10", "volume": "800", "turnover": "44000000"},
        ])

    api_client.app.state.action_service = ActionService(
        api_repository,
        Settings(database_path=tmp_path / "unused.sqlite3"),
        market_spot_fetchers=(
            ("AKShare·东方财富", eastmoney_unavailable),
            ("AKShare·腾讯", tencent_spot),
        ),
        market_industries_fetcher=_no_industries,
    )

    refreshed = api_client.post("/api/v1/market-rankings/refresh")

    assert refreshed.status_code == 200
    assert refreshed.json()["data"]["details"] == {"source": "AKShare·腾讯", "item_count": 8}
    cached = api_client.get("/api/v1/market-rankings").json()["data"]
    assert cached["source"] == "AKShare·腾讯"
    assert cached["items"]["gainers"][0]["ts_code"] == "600519.SH"


def test_tencent_beijing_exchange_code_uses_the_bj_suffix(api_client, api_repository, tmp_path) -> None:
    def tencent_spot() -> pd.DataFrame:
        return pd.DataFrame([
            {"code": "920238", "name": "北交所示例", "zxj": "10", "zdf": "1", "volume": "100", "turnover": "1000"},
        ])

    api_client.app.state.action_service = ActionService(
        api_repository,
        Settings(database_path=tmp_path / "unused.sqlite3"),
        market_spot_fetchers=(("AKShare·腾讯", tencent_spot),),
        market_industries_fetcher=_no_industries,
    )

    assert api_client.post("/api/v1/market-rankings/refresh").status_code == 200
    assert api_client.get("/api/v1/market-rankings").json()["data"]["items"]["gainers"][0]["ts_code"] == "920238.BJ"


def test_market_ranking_refresh_freezes_a_source_backed_industry_snapshot(api_client, api_repository, tmp_path) -> None:
    lookups: list[tuple[str, ...]] = []

    def lookup_industries(ts_codes: tuple[str, ...], _checked_at):
        lookups.append(ts_codes)
        return {
            ts_code: ("银行" if ts_code == "600000.SH" else None, "Tushare")
            for ts_code in ts_codes
        }

    api_client.app.state.action_service = ActionService(
        api_repository,
        Settings(database_path=tmp_path / "unused.sqlite3"),
        market_spot_fetcher=_spot_frame,
        market_industries_fetcher=lookup_industries,
    )

    assert api_client.post("/api/v1/market-rankings/refresh").status_code == 200
    cached = api_client.get("/api/v1/market-rankings").json()["data"]
    gainers = {item["ts_code"]: item for item in cached["items"]["gainers"]}

    assert lookups == [("000001.SZ", "600000.SH", "600519.SH")]
    assert gainers["600000.SH"]["industry_name"] == "银行"
    assert gainers["600000.SH"]["industry_source"] == "Tushare"
    assert gainers["600000.SH"]["industry_checked_at"] is not None
    assert gainers["000001.SZ"]["industry_name"] is None
    assert gainers["000001.SZ"]["industry_source"] is None
