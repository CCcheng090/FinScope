from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from finscope.data import DailyBar
from finscope.services.technical_research_facts import (
    AKShareMoneyFlowAdapter,
    MoneyFlowCollection,
    TushareMoneyFlowAdapter,
    build_technical_snapshot,
    collect_money_flow,
    build_technical_research_evidence,
)


AS_OF = datetime(2026, 7, 28)


def make_bars(count: int = 60) -> list[DailyBar]:
    return [
        DailyBar(
            ts_code="000001.SZ",
            traded_at=AS_OF - timedelta(days=count - 1 - index),
            open=float(index + 1),
            high=float(index + 2),
            low=float(index + 0.5),
            close=float(index + 1),
            volume=600.0 if index == count - 1 else 500.0,
            source_id=f"tushare-daily-000001.SZ-{(AS_OF - timedelta(days=count - 1 - index)).strftime('%Y%m%d')}",
        )
        for index in range(count)
    ]


def test_daily_bars_build_auditable_technical_snapshot() -> None:
    snapshot = build_technical_snapshot(make_bars())

    assert snapshot.moving_averages.ma5 == pytest.approx(58.0)
    assert snapshot.moving_averages.ma20 == pytest.approx(50.5)
    assert snapshot.moving_averages.ma60 == pytest.approx(30.5)
    assert snapshot.macd.dif is not None
    assert snapshot.macd.dea is not None
    assert snapshot.macd.histogram is not None
    assert snapshot.volume.latest_volume == 600.0
    assert snapshot.volume.volume_ratio_5d == pytest.approx(1.2)
    assert snapshot.coverage.money_flow == "来源不可用"
    assert snapshot.daily_source_ids[-1] == "tushare-daily-000001.SZ-20260728"


def test_insufficient_daily_bars_never_invents_ma60_or_macd() -> None:
    snapshot = build_technical_snapshot(make_bars(30))

    assert snapshot.moving_averages.ma60 is None
    assert snapshot.macd.dif is None
    assert "日线不足60根" in snapshot.data_gaps


def test_snapshot_exposes_indicator_relationships_crosses_and_volume_change() -> None:
    snapshot = build_technical_snapshot(make_bars())

    assert snapshot.close_vs_ma.ma5 == "上方"
    assert snapshot.ma_arrangement == "多头排列"
    assert snapshot.macd.cross in {"金叉", "死叉", "未发生交叉"}
    assert snapshot.macd.histogram_trend in {"放大", "缩小", "持平"}
    assert snapshot.volume.volume_change_5d is not None


def test_short_snapshot_discloses_missing_relationship_windows() -> None:
    snapshot = build_technical_snapshot(make_bars(5))

    assert snapshot.close_vs_ma.ma60 == "未覆盖"
    assert snapshot.ma_arrangement == "未覆盖"
    assert snapshot.macd.cross == "未覆盖"
    assert "MACD 交叉状态未覆盖" in snapshot.data_gaps
    assert snapshot.coverage.daily_bars == "可用"
    assert snapshot.coverage.moving_averages == "数据不足"
    assert snapshot.coverage.macd == "数据不足"
    assert snapshot.coverage.volume == "数据不足"
    assert snapshot.coverage.money_flow == "来源不可用"
    assert "日线不足60根" in snapshot.coverage.macd_reason


class FailingTushare:
    def fetch(self, ts_code: str, *, checked_at: datetime) -> MoneyFlowCollection:
        raise RuntimeError("Tushare unavailable")


class AkShareFlowStub:
    def fetch(self, ts_code: str, *, checked_at: datetime) -> MoneyFlowCollection:
        return MoneyFlowCollection.available(
            ts_code=ts_code,
            provider="AKShare",
            endpoint="stock_individual_fund_flow",
            as_of=checked_at,
            unit="元",
            main_net_inflow=123.4,
            field_semantics="主力净流入-净额",
        )


class FailingAkShare:
    def fetch(self, ts_code: str, *, checked_at: datetime) -> MoneyFlowCollection:
        raise RuntimeError("AKShare unavailable")


def test_money_flow_uses_akshare_only_after_tushare_unavailable() -> None:
    result = collect_money_flow(
        "000001.SZ", tushare=FailingTushare(), akshare=AkShareFlowStub(), checked_at=AS_OF,
    )

    assert result.provider == "AKShare"
    assert result.coverage == "可用"
    assert result.source is not None
    assert result.source.source_id.startswith("akshare-moneyflow-")
    assert "单位=元" in result.source.excerpt
    assert "字段口径=主力净流入-净额" in result.source.excerpt


def test_money_flow_failure_is_not_reported_as_neutral_flow() -> None:
    result = collect_money_flow(
        "000001.SZ", tushare=FailingTushare(), akshare=FailingAkShare(), checked_at=AS_OF,
    )

    assert result.coverage == "未覆盖"
    assert result.main_net_inflow is None
    assert "来源不可用" in result.data_gap


def test_stale_tushare_flow_falls_back_to_fresh_akshare_flow() -> None:
    stale = MoneyFlowCollection.available(
        ts_code="000001.SZ", provider="Tushare", endpoint="moneyflow",
        as_of=AS_OF - timedelta(days=8), checked_at=AS_OF, unit="万元",
        main_net_inflow=1, field_semantics="net_mf_amount",
    )
    fresh = MoneyFlowCollection.available(
        ts_code="000001.SZ", provider="AKShare", endpoint="flow",
        as_of=AS_OF - timedelta(days=1), checked_at=AS_OF, unit="元",
        main_net_inflow=2, field_semantics="主力净流入-净额",
    )
    class Provider:
        def __init__(self, result): self.result = result
        def fetch(self, *_args, **_kwargs): return self.result

    result = collect_money_flow(
        "000001.SZ", tushare=Provider(stale), akshare=Provider(fresh), checked_at=AS_OF,
        reference_as_of=AS_OF,
    )

    assert result.provider == "AKShare"


def test_stale_money_flow_is_uncovered_when_no_fresh_provider_exists() -> None:
    stale = MoneyFlowCollection.available(
        ts_code="000001.SZ", provider="Tushare", endpoint="moneyflow",
        as_of=AS_OF - timedelta(days=8), checked_at=AS_OF, unit="万元",
        main_net_inflow=1, field_semantics="net_mf_amount",
    )
    class Provider:
        def fetch(self, *_args, **_kwargs): return stale

    result = collect_money_flow(
        "000001.SZ", tushare=Provider(), akshare=None, checked_at=AS_OF,
        reference_as_of=AS_OF,
    )

    assert result.coverage == "未覆盖"
    assert "时效" in result.data_gap


def test_future_money_flow_is_rejected_not_mixed_with_cached_daily() -> None:
    future = MoneyFlowCollection.available(
        ts_code="000001.SZ", provider="Tushare", endpoint="moneyflow",
        as_of=AS_OF + timedelta(days=1), checked_at=AS_OF, unit="万元",
        main_net_inflow=1, field_semantics="net_mf_amount（净流入金额）",
    )
    class Provider:
        def fetch(self, *_args, **_kwargs): return future

    result = collect_money_flow(
        "000001.SZ", tushare=Provider(), akshare=None, checked_at=AS_OF,
        reference_as_of=AS_OF,
    )

    assert result.coverage == "未覆盖"
    assert "晚于缓存日线" in result.data_gap


def test_frozen_technical_source_uses_provider_aware_money_flow_labels() -> None:
    tushare = MoneyFlowCollection.available(
        ts_code="000001.SZ", provider="Tushare", endpoint="moneyflow", as_of=AS_OF,
        checked_at=AS_OF, unit="万元", main_net_inflow=1, main_net_inflow_5d=2,
        field_semantics="net_mf_amount（净流入金额）",
    )
    akshare = MoneyFlowCollection.available(
        ts_code="000001.SZ", provider="AKShare", endpoint="flow", as_of=AS_OF,
        checked_at=AS_OF, unit="元", main_net_inflow=1, main_net_inflow_5d=2,
        field_semantics="主力净流入-净额",
    )

    tushare_excerpt = build_technical_research_evidence("000001.SZ", make_bars(), money_flow=tushare).technical_source.excerpt
    akshare_excerpt = build_technical_research_evidence("000001.SZ", make_bars(), money_flow=akshare).technical_source.excerpt

    assert "净流入金额=1万元；近5日净流入金额累计=2万元" in tushare_excerpt
    assert "主力净流入=1元；近5日主力净流入累计=2元" in akshare_excerpt


class TushareMoneyFlowClientStub:
    def __init__(self) -> None:
        self.request: dict[str, str] | None = None

    def moneyflow(self, **kwargs: str) -> list[dict[str, object]]:
        self.request = kwargs
        return [
            {
                "trade_date": f"202607{day:02d}", "net_mf_amount": amount,
                "buy_lg_amount": 900.0, "sell_lg_amount": 1.0,
                "buy_elg_amount": 400.0, "sell_elg_amount": 2.0,
            }
            for day, amount in ((21, 1.0), (22, 2.0), (23, 3.0), (24, 4.0), (27, 5.0))
        ]


def test_tushare_moneyflow_uses_documented_net_amount_and_recent_five_trading_days() -> None:
    client = TushareMoneyFlowClientStub()
    result = TushareMoneyFlowAdapter(client=client).fetch("000001.SZ", checked_at=AS_OF)

    assert result.coverage == "可用"
    assert result.as_of == datetime(2026, 7, 27)
    assert result.main_net_inflow == 5.0  # net_mf_amount, not a large-order sum
    assert result.main_net_inflow_5d == 15.0
    assert result.large_order_net_inflow == 899.0
    assert result.extra_large_order_net_inflow == 398.0
    assert client.request is not None
    assert client.request["start_date"] < client.request["end_date"]
    assert "net_mf_amount" in client.request["fields"]
    assert result.source is not None
    assert "近5交易日净流入金额累计=15" in result.source.excerpt
    assert "主力净流入=" not in result.source.excerpt


class SparseTushareMoneyFlowClientStub:
    def moneyflow(self, **kwargs: str) -> list[dict[str, object]]:
        return [{
            "trade_date": "20260727", "net_mf_amount": 5.0,
            "buy_lg_amount": 1.0, "sell_lg_amount": 0.0,
            "buy_elg_amount": 2.0, "sell_elg_amount": 0.0,
        }]


def test_sparse_same_provider_flow_keeps_daily_fact_but_discloses_five_day_gap() -> None:
    result = TushareMoneyFlowAdapter(client=SparseTushareMoneyFlowClientStub()).fetch(
        "000001.SZ", checked_at=AS_OF,
    )

    assert result.coverage == "可用"
    assert result.main_net_inflow == 5.0
    assert result.main_net_inflow_5d is None
    assert result.data_gap is not None and "近5交易日" in result.data_gap
    assert result.source is not None
    for required in ("Provider=Tushare", "接口=moneyflow", "数据日期=2026-07-27", "单位=万元", "字段口径=net_mf_amount"):
        assert required in result.source.excerpt


class AkShareMoneyFlowClientStub:
    def stock_individual_fund_flow(self, *, stock: str, market: str) -> list[dict[str, object]]:
        assert (stock, market) == ("000001", "sz")
        return [
            {"日期": f"2026-07-{day:02d}", "主力净流入-净额": amount,
             "大单净流入-净额": amount + 10, "超大单净流入-净额": amount + 20}
            for day, amount in ((21, 1.0), (22, 2.0), (23, 3.0), (24, 4.0), (27, 5.0))
        ]


def test_akshare_adapter_maps_chinese_columns_with_unit_and_same_provider_five_day_sum() -> None:
    result = AKShareMoneyFlowAdapter(client=AkShareMoneyFlowClientStub()).fetch(
        "000001.SZ", checked_at=AS_OF,
    )

    assert result.coverage == "可用"
    assert result.as_of == datetime(2026, 7, 27)
    assert result.unit == "元"
    assert result.main_net_inflow == 5.0
    assert result.main_net_inflow_5d == 15.0
    assert result.large_order_net_inflow == 15.0
    assert result.extra_large_order_net_inflow == 25.0


class InvalidAkShareMoneyFlowClientStub:
    def stock_individual_fund_flow(self, **kwargs: str) -> list[dict[str, object]]:
        return [{"日期": "2026-07-27", "主力净流入-净额": float("nan")}]


class NonFiniteTushareMoneyFlowClientStub:
    def moneyflow(self, **kwargs: str) -> list[dict[str, object]]:
        return [{"trade_date": "20260727", "net_mf_amount": float("inf")}]


def test_nonfinite_or_missing_moneyflow_values_are_uncovered_not_numeric_facts() -> None:
    tushare_result = TushareMoneyFlowAdapter(client=NonFiniteTushareMoneyFlowClientStub()).fetch(
        "000001.SZ", checked_at=AS_OF,
    )
    akshare_result = AKShareMoneyFlowAdapter(client=InvalidAkShareMoneyFlowClientStub()).fetch(
        "000001.SZ", checked_at=AS_OF,
    )

    assert tushare_result.coverage == "未覆盖"
    assert tushare_result.main_net_inflow is None
    assert akshare_result.coverage == "未覆盖"
    assert akshare_result.main_net_inflow is None


class RaisingTushareClient:
    def moneyflow(self, **kwargs: str) -> list[dict[str, object]]:
        raise RuntimeError("provider down")


def test_actual_adapters_fallback_from_tushare_exception_to_akshare_client() -> None:
    result = collect_money_flow(
        "000001.SZ",
        tushare=TushareMoneyFlowAdapter(client=RaisingTushareClient()),
        akshare=AKShareMoneyFlowAdapter(client=AkShareMoneyFlowClientStub()),
        checked_at=AS_OF,
    )

    assert result.coverage == "可用"
    assert result.provider == "AKShare"
    assert result.source is not None and result.source.source_id.startswith("akshare-moneyflow-")


def test_technical_snapshot_and_excerpt_expose_liquidity_zone_4tier_risk_and_exact_limits() -> None:
    evidence = build_technical_research_evidence(
        "000001.SZ", make_bars(60), security_name="平安银行",
    )
    snap = evidence.snapshot
    pos = snap.position_liquidity
    risk = snap.historical_risk

    assert pos.avg_amount_20d_yuan is not None
    assert pos.low_liquidity_2e is True  # synthetic 500 lots * ~50 RMB * 100 << 2亿
    assert pos.chg_5d_pct is not None
    assert pos.zone_window_bars == 60
    assert pos.zone_120d is not None and 0.9 <= pos.zone_120d <= 1.0
    assert pos.chase_high_warning is True
    assert pos.next_limit_up == pytest.approx(66.0)
    assert pos.next_limit_down == pytest.approx(54.0)
    assert pos.limit_ratio == pytest.approx(0.10)

    assert risk.window_bars == 60
    assert risk.ann_vol_pct is not None and risk.ann_vol_pct > 0
    assert risk.max_drawdown_pct == 0.0  # monotonically rising synthetic bars
    assert risk.worst_5d_pct is not None
    assert risk.worst_20d_pct is not None

    excerpt = evidence.technical_source.excerpt
    assert "20日估算日均成交额=" in excerpt
    assert "低于2亿流动性预警=是" in excerpt
    assert "近60日价格区间分位=" in excerpt
    assert "四层历史回撤(近60日)=" in excerpt
    assert "次日精确涨跌停参考=±10%涨停66.00/跌停54.00" in excerpt

    # ST main-board security uses exact 5% limit ratio
    st_snap = build_technical_snapshot(make_bars(60), ts_code="000001.SZ", security_name="*ST样例")
    assert st_snap.position_liquidity.limit_ratio == pytest.approx(0.05)
    assert st_snap.position_liquidity.next_limit_up == pytest.approx(63.0)

    # Short 5-bar series keeps unavailable metrics honestly None / 未覆盖
    short_ev = build_technical_research_evidence("000001.SZ", make_bars(5))
    assert short_ev.snapshot.position_liquidity.avg_amount_20d_yuan is None
    assert short_ev.snapshot.position_liquidity.zone_120d is None
    assert short_ev.snapshot.historical_risk.ann_vol_pct is None
    assert short_ev.snapshot.historical_risk.max_drawdown_pct is None
    assert "20日估算日均成交额=未覆盖（低于2亿流动性预警=未覆盖）" in short_ev.technical_source.excerpt
