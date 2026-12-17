"""Tests for Phase 4: Pluggable deterministic scoring strategies, v3 numeric parity, and Shadow Diff."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from finscope.api.main import create_app
from finscope.config import Settings
from finscope.data.models import DailyBar
from finscope.research.facts import ValuationSnapshot, VerifiedEvent
from finscope.research.scoring import (
    AttentionRating,
    FinancialSnapshot,
    HardRiskFlag,
    IndustryKind,
    ResearchStyle,
    build_scorecard,
)
from finscope.research.strategy_registry import (
    DEFAULT_SCORING_STRATEGY_ID,
    ScoringStrategySpec,
    get_builtin_strategy_for_style,
    load_builtin_scoring_strategies,
)
from finscope.services.strategy_shadow_diff import ScoringStrategyService
from finscope.storage import ScreenerSnapshotRow, SQLiteRepository


def _rising_bars(ts_code: str = "600519.SH", count: int = 80) -> list[DailyBar]:
    start = datetime(2026, 8, 1)
    bars: list[DailyBar] = []
    price = 100.0
    for i in range(count):
        price *= 1.006
        bars.append(
            DailyBar(
                ts_code=ts_code,
                traded_at=start + timedelta(days=i),
                open=round(price * 0.995, 2),
                high=round(price * 1.01, 2),
                low=round(price * 0.99, 2),
                close=round(price, 2),
                volume=100_000.0 + i * 500.0,
                source_id=f"bar-{i}",
            )
        )
    return bars


def test_builtin_strategies_contain_only_three_backtested_v4_specs_for_short_mid_long() -> None:
    specs = load_builtin_scoring_strategies()
    assert set(specs) == {
        "attention_v4_short_momentum",
        "attention_v4_a_share_balanced",
        "attention_v4_value_lowvol",
    }
    assert DEFAULT_SCORING_STRATEGY_ID == "attention_v4_a_share_balanced"
    assert get_builtin_strategy_for_style("momentum").strategy_id == "attention_v4_short_momentum"
    assert get_builtin_strategy_for_style("balanced").strategy_id == "attention_v4_a_share_balanced"
    assert get_builtin_strategy_for_style("value").strategy_id == "attention_v4_value_lowvol"

    as_of = datetime(2026, 10, 22)
    bars = _rising_bars()
    fin = FinancialSnapshot(
        report_period_end=datetime(2026, 9, 30),
        published_at=datetime(2026, 10, 15),
        source_id="fin-1",
        revenue_yoy=24.0,
        net_profit_yoy=22.0,
        roe=18.0,
        operating_cashflow=500.0,
        debt_to_asset=30.0,
    )
    val = ValuationSnapshot(
        ts_code="600519.SH",
        as_of=as_of,
        source_ids=("val-1", "peer-1"),
        pe_ttm=18.0,
        pb=3.5,
        industry_name="白酒",
        industry_pe_percentile=0.25,
        industry_pb_percentile=0.35,
        pe_peer_count=20,
        pb_peer_count=20,
        valuation_method="tushare_daily_basic_exact_industry",
        valuation_method_version="v1",
        peer_evidence_source_id="peer-1",
        source_verified=True,
    )
    ev = VerifiedEvent(
        event_id="ev-1",
        ts_code="600519.SH",
        kind="official_announcement",
        title="业绩预增",
        occurred_at=datetime(2026, 10, 18),
        source_id="ann-1",
        verified=True,
        deterministic_impact="positive",
        impact_rule_version="event-v1",
    )

    for style, expected_id, expected_extra in (
        (ResearchStyle.MOMENTUM, "attention_v4_short_momentum", "liquidity_position"),
        (ResearchStyle.BALANCED, "attention_v4_a_share_balanced", "liquidity_position"),
        (ResearchStyle.VALUE, "attention_v4_value_lowvol", "risk_lowvol"),
    ):
        spec = get_builtin_strategy_for_style(style.value)
        assert spec.strategy_id == expected_id
        assert spec.style == style.value
        card = build_scorecard(
            ts_code="600519.SH", as_of=as_of, industry_kind=IndustryKind.NON_FINANCIAL,
            bars=bars, financial_snapshot=fin, valuation_snapshot=val, verified_events=[ev],
            strategy=spec,
        )
        assert card.policy_version == spec.policy_version
        assert card.coverage_rate == 1.0
        assert card.factor_scores[expected_extra] is not None
        assert card.score >= 70.0


def test_pluggable_strategy_enforces_hard_risk_and_low_coverage_safety_floors() -> None:
    specs = load_builtin_scoring_strategies()
    as_of = datetime(2026, 10, 22)
    bars = _rising_bars()

    # Hard risk must still force STRONG_BEAR under any pluggable strategy
    card_risk = build_scorecard(
        ts_code="600519.SH", as_of=as_of, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=bars,
        hard_risks=[HardRiskFlag(code="st", label="ST风险", source_id="risk-1")],
        strategy=specs["attention_v4_short_momentum"],
    )
    assert card_risk.hard_risk_triggered is True
    assert card_risk.rating == AttentionRating.STRONG_BEAR

    # Invalid weights (not summing to 100) rejected cleanly
    raw = specs["attention_v4_a_share_balanced"].model_dump(mode="json")
    raw["strategy_id"] = "bad_weights_v1"
    raw["factors"][0]["weight"] = 80
    with pytest.raises(ValueError, match="must sum to 100"):
        ScoringStrategySpec.model_validate(raw)


def test_three_cached_strategies_switch_instantly_and_custom_import_recomputes(tmp_path: Path) -> None:
    db_path = tmp_path / "scoring_diff.sqlite3"
    repo = SQLiteRepository(db_path)
    now = datetime(2026, 12, 10, 15, 0, 0)
    repo.bulk_upsert_screener_snapshots([
        ScreenerSnapshotRow(
            ts_code="000001.SZ", name="高趋势低基本面", industry_name="软件服务",
            latest_price=20.0, change_percent=4.5, turnover_rate=5.0, volume=1000.0, amount=2e8,
            pe_ttm=45.0, pb=5.0, hot_rank=1, is_csi300=False, in_watchlist=True,
            score=64.0, rating="看多", coverage_rate=1.0, hard_risk_triggered=False,
            risk_penalty=0.0, risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
            risk_qualified_wording="ok", reason="数据完整", data_gaps=(), as_of=now, updated_at=now,
            technical_score=92.0, fundamental_score=35.0, valuation_score=30.0, event_delta=0.0,
            technical_rating="强烈看多", liquidity_position_score=83.0, risk_lowvol_score=35.0,
        ),
        ScreenerSnapshotRow(
            ts_code="600519.SH", name="高价值弱趋势", industry_name="白酒",
            latest_price=1500.0, change_percent=-0.5, turnover_rate=0.4, volume=500.0, amount=8e8,
            pe_ttm=20.0, pb=6.0, hot_rank=2, is_csi300=True, in_watchlist=True,
            score=67.0, rating="看多", coverage_rate=1.0, hard_risk_triggered=False,
            risk_penalty=0.0, risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
            risk_qualified_wording="ok", reason="数据完整", data_gaps=(), as_of=now, updated_at=now,
            technical_score=40.0, fundamental_score=90.0, valuation_score=85.0, event_delta=0.0,
            technical_rating="看空", liquidity_position_score=76.0, risk_lowvol_score=90.0,
        ),
    ])
    app = create_app(
        settings=Settings(environment="test", database_path=db_path, auto_warmup=False),
        repository=repo,
    )
    client = TestClient(app)

    # 1. GET lists exactly the 3 backtested built-in v4 strategies read-only
    r_list = client.get("/api/v1/operations/scoring-strategies")
    assert r_list.status_code == 200
    assert r_list.json()["data"]["active_strategy_id"] == "attention_v4_a_share_balanced"
    assert [s["strategy_id"] for s in r_list.json()["data"]["strategies"]] == [
        "attention_v4_short_momentum",
        "attention_v4_a_share_balanced",
        "attention_v4_value_lowvol",
    ]

    # 2. Shadow Diff endpoint is removed (404)
    assert client.post(
        "/api/v1/operations/scoring-strategies/preview-diff",
        json={"candidate_strategy_id": "attention_v4_short_momentum"},
    ).status_code == 404

    # 3. Switching to a built-in server-cached strategy is instant (zero recompute) and screener serves cached scores
    r_switch = client.post(
        "/api/v1/operations/scoring-strategies/activate",
        json={"strategy_id": "attention_v4_short_momentum"},
    )
    assert r_switch.status_code == 200
    assert r_switch.json()["data"]["active_strategy_id"] == "attention_v4_short_momentum"
    assert r_switch.json()["data"]["recomputed_count"] is None

    r_mom = client.get("/api/v1/stocks/screener?style=momentum&sort=score_desc")
    assert r_mom.status_code == 200
    assert [item["ts_code"] for item in r_mom.json()["data"]["items"]] == ["000001.SZ", "600519.SH"]
    r_val = client.get("/api/v1/stocks/screener?style=value&sort=score_desc")
    assert r_val.status_code == 200
    assert [item["ts_code"] for item in r_val.json()["data"]["items"]] == ["600519.SH", "000001.SZ"]

    # 4. Import custom v4 strategy & activate -> locally recomputes cached rows
    custom_spec = load_builtin_scoring_strategies()["attention_v4_a_share_balanced"].model_dump(mode="json")
    custom_spec["strategy_id"] = "custom_v4_a_share_momentum"
    custom_spec["version"] = "4.1.0"
    custom_spec["policy_version"] = "custom-v4"
    custom_spec["display_name"] = "我的自定义策略"
    custom_spec["factors"] = [
        {**slot, "weight": {"technical": 60, "liquidity_position": 10, "fundamental": 20, "valuation": 10}[slot["factor_name"]]}
        for slot in custom_spec["factors"]
    ]

    r_imp = client.post(
        "/api/v1/operations/scoring-strategies/import",
        json={"strategy": custom_spec, "activate": True},
    )
    assert r_imp.status_code == 200
    d_imp = r_imp.json()["data"]
    assert d_imp["active_strategy_id"] == "custom_v4_a_share_momentum"
    assert d_imp["recomputed_count"] == 2

    after_rows = {row.ts_code: row for row in repo.list_all_screener_snapshots()}
    # 0.60 * 92 + 0.10 * 83 + 0.20 * 35 + 0.10 * 30 = 55.2 + 8.3 + 7.0 + 3.0 = 73.5
    assert after_rows["000001.SZ"].score == 73.5


def test_exact_a_share_decimal_limit_prices_avoid_bankers_rounding() -> None:
    from finscope.research.a_share_rules import calc_limit_prices

    # 6.75 * 1.10 = 7.425 -> ROUND_HALF_UP = 7.43 (Python float round() gives 7.42)
    up, down, ratio = calc_limit_prices(6.75, "000001.SZ")
    assert (up, down, ratio) == (7.43, 6.08, 0.10)

    # ChiNext / STAR = 20% even if ST
    assert calc_limit_prices(10.0, "300750.SZ") == (12.0, 8.0, 0.20)
    assert calc_limit_prices(10.0, "688981.SH", security_name="*ST科创") == (12.0, 8.0, 0.20)
    # BSE = 30%
    assert calc_limit_prices(10.0, "830799.BJ") == (13.0, 7.0, 0.30)
    # Main-board ST = 5%
    assert calc_limit_prices(5.0, "600001.SH", security_name="*ST主板") == (5.25, 4.75, 0.05)


def test_liquidity_position_v1_penalizes_under_2e_trap_and_chase_high() -> None:
    from finscope.research.factors import FactorContext, calc_liquidity_position_v1

    as_of = datetime(2026, 10, 22)

    def _make_series(
        *, ts_code: str, daily_volume_lots: float, spike_last_5: bool = False,
    ) -> list[DailyBar]:
        start = datetime(2026, 8, 1)
        bars: list[DailyBar] = []
        # 80 bars oscillating in [10, 20], finishing mid-range unless spike_last_5=True
        for i in range(80):
            if i < 40:
                price = 10.0 + (i / 40.0) * 10.0  # 10 -> 20
            elif i < 75:
                price = 20.0 - ((i - 40) / 35.0) * 5.0  # 20 -> 15 (mid-zone 0.50)
            else:
                price = 15.0 * (1.06 ** (i - 74)) if spike_last_5 else 15.2
            bars.append(
                DailyBar(
                    ts_code=ts_code,
                    traded_at=start + timedelta(days=i),
                    open=round(price * 0.99, 2),
                    high=round(price * 1.01, 2),
                    low=round(price * 0.98, 2),
                    close=round(price, 2),
                    volume=daily_volume_lots,
                    source_id=f"{ts_code}-bar-{i}",
                )
            )
        return bars

    # 1. Low liquidity (<2亿): price ~15, vol=30,000 lots -> ~0.45亿/day -> hard capped <= 42
    illiquid = calc_liquidity_position_v1(
        FactorContext(
            ts_code="000100.SZ", as_of=as_of, industry_kind=IndustryKind.NON_FINANCIAL,
            bars=_make_series(ts_code="000100.SZ", daily_volume_lots=30_000.0),
            financial_snapshot=None, valuation_snapshot=None, verified_events=(),
            max_age_days=10, params={},
        )
    )
    assert illiquid.status == "available"
    assert illiquid.score is not None and illiquid.score <= 42.0
    assert illiquid.extra_details["low_liquidity_2e"] is True

    # 2. Healthy liquidity (>=15亿) in healthy mid-zone (~0.52) -> high score (>75)
    healthy = calc_liquidity_position_v1(
        FactorContext(
            ts_code="000200.SZ", as_of=as_of, industry_kind=IndustryKind.NON_FINANCIAL,
            bars=_make_series(ts_code="000200.SZ", daily_volume_lots=1_100_000.0),
            financial_snapshot=None, valuation_snapshot=None, verified_events=(),
            max_age_days=10, params={},
        )
    )
    assert healthy.status == "available"
    assert healthy.score is not None and healthy.score >= 75.0
    assert healthy.extra_details["low_liquidity_2e"] is False
    assert healthy.extra_details["chase_high_warning"] is False

    # 3. Same healthy liquidity, but spiked >25% in 5 days to >0.95 zone -> penalized
    overheated = calc_liquidity_position_v1(
        FactorContext(
            ts_code="000300.SZ", as_of=as_of, industry_kind=IndustryKind.NON_FINANCIAL,
            bars=_make_series(ts_code="000300.SZ", daily_volume_lots=1_100_000.0, spike_last_5=True),
            financial_snapshot=None, valuation_snapshot=None, verified_events=(),
            max_age_days=10, params={},
        )
    )
    assert overheated.status == "available"
    assert overheated.extra_details["chase_high_warning"] is True
    assert overheated.score is not None and overheated.score < healthy.score - 20.0

    # 4. Fresh but short history (<20 bars) honestly returns missing
    short = calc_liquidity_position_v1(
        FactorContext(
            ts_code="000400.SZ", as_of=as_of, industry_kind=IndustryKind.NON_FINANCIAL,
            bars=_rising_bars("000400.SZ", count=80)[-10:],
            financial_snapshot=None, valuation_snapshot=None, verified_events=(),
            max_age_days=10, params={},
        )
    )
    assert short.score is None and short.status == "missing"


def test_risk_lowvol_v1_rewards_calm_low_drawdown_over_volatile_crash() -> None:
    from finscope.research.factors import FactorContext, calc_risk_lowvol_v1

    as_of = datetime(2026, 10, 22)
    start = datetime(2026, 8, 1)

    calm_bars: list[DailyBar] = []
    wild_bars: list[DailyBar] = []
    calm_p = 20.0
    wild_p = 20.0
    for i in range(80):
        calm_p *= 1.003 if i % 2 == 0 else 0.998
        # Wild stock swings +/-6% and suffers a sharp drawdown
        if 30 <= i < 55:
            wild_p *= 0.975
        else:
            wild_p *= 1.06 if i % 2 == 0 else 0.95
        calm_bars.append(
            DailyBar(
                ts_code="600900.SH", traded_at=start + timedelta(days=i),
                open=round(calm_p, 2), high=round(calm_p * 1.005, 2),
                low=round(calm_p * 0.995, 2), close=round(calm_p, 2),
                volume=500_000.0, source_id=f"calm-{i}",
            )
        )
        wild_bars.append(
            DailyBar(
                ts_code="300999.SZ", traded_at=start + timedelta(days=i),
                open=round(wild_p, 2), high=round(wild_p * 1.02, 2),
                low=round(wild_p * 0.98, 2), close=round(wild_p, 2),
                volume=500_000.0, source_id=f"wild-{i}",
            )
        )

    calm = calc_risk_lowvol_v1(
        FactorContext(
            ts_code="600900.SH", as_of=as_of, industry_kind=IndustryKind.NON_FINANCIAL,
            bars=calm_bars, financial_snapshot=None, valuation_snapshot=None,
            verified_events=(), max_age_days=10, params={},
        )
    )
    wild = calc_risk_lowvol_v1(
        FactorContext(
            ts_code="300999.SZ", as_of=as_of, industry_kind=IndustryKind.NON_FINANCIAL,
            bars=wild_bars, financial_snapshot=None, valuation_snapshot=None,
            verified_events=(), max_age_days=10, params={},
        )
    )
    assert calm.status == "available" and wild.status == "available"
    assert calm.score is not None and wild.score is not None
    assert calm.score > 85.0
    assert wild.score < 45.0
    assert calm.extra_details["max_drawdown_pct"] > wild.extra_details["max_drawdown_pct"]
    assert calm.extra_details["ann_vol_pct"] < wild.extra_details["ann_vol_pct"]


def test_builtin_v4_strategies_build_scorecards_and_run_shadow_diff_with_cached_bars(
    tmp_path: Path,
) -> None:
    specs = load_builtin_scoring_strategies()
    assert "attention_v4_a_share_balanced" in specs
    assert "attention_v4_value_lowvol" in specs

    as_of = datetime(2026, 10, 22)
    bars = _rising_bars("600519.SH", count=80)
    card_v4_bal = build_scorecard(
        ts_code="600519.SH", as_of=as_of, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=bars, strategy=specs["attention_v4_a_share_balanced"],
    )
    assert card_v4_bal.policy_version == "attention-v4-balanced"
    assert "liquidity_position" in card_v4_bal.factor_scores
    assert card_v4_bal.factor_scores["liquidity_position"] is not None
    assert card_v4_bal.factor_details["liquidity_position"]["weight"] == 15.0

    card_v4_val = build_scorecard(
        ts_code="600519.SH", as_of=as_of, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=bars, strategy=specs["attention_v4_value_lowvol"],
    )
    assert card_v4_val.policy_version == "attention-v4-value-lowvol"
    assert "risk_lowvol" in card_v4_val.factor_scores
    assert card_v4_val.factor_scores["risk_lowvol"] is not None
    assert card_v4_val.factor_details["risk_lowvol"]["weight"] == 25.0

    # Verify Shadow Diff & activation evaluate v4 extra slots using cached SQLite daily_bars
    db_path = tmp_path / "v4_shadow.sqlite3"
    repo = SQLiteRepository(db_path)
    from finscope.data.models import Security
    from finscope.models import SourceReference

    repo.upsert_securities([Security(ts_code="600519.SH", name="示例蓝筹")])
    repo.upsert_sources([
        SourceReference(
            source_id=b.source_id, source_type="market", title="日线",
            published_at=b.traded_at, excerpt="行情",
        )
        for b in bars
    ])
    repo.upsert_daily_bars(bars)
    repo.bulk_upsert_screener_snapshots([
        ScreenerSnapshotRow(
            ts_code="600519.SH", name="示例蓝筹", industry_name="白酒",
            latest_price=160.0, change_percent=0.6, turnover_rate=0.5, volume=100_000.0,
            amount=1.6e9, pe_ttm=20.0, pb=5.0, hot_rank=1, is_csi300=True, in_watchlist=True,
            score=75.0, rating="强烈看多", coverage_rate=1.0, hard_risk_triggered=False,
            risk_penalty=0.0, risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
            risk_qualified_wording="ok", reason="数据完整", data_gaps=(), as_of=as_of,
            updated_at=as_of, technical_score=80.0, fundamental_score=80.0, valuation_score=80.0,
            event_delta=0.0, technical_rating="强烈看多",
        )
    ])

    svc = ScoringStrategyService(repo)
    materialized = svc.materialize_three_strategy_caches()
    assert materialized == 1
    row = repo.list_all_screener_snapshots()[0]
    assert row.liquidity_position_score is not None
    assert row.risk_lowvol_score is not None
    assert row.momentum_score is not None
    assert row.balanced_score is not None
    # Calm rising bars have high risk_lowvol (>90) so v4 value_lowvol cached score > 80!
    assert row.value_score is not None and row.value_score > 80.0
    assert repo.query_screener(style="value").items[0].score == row.value_score

    # Confirm ScorecardResearchContext works seamlessly with a v4 scorecard
    from finscope.services.scorecard_research import build_scorecard_research_context

    ctx = build_scorecard_research_context(repo, card_v4_val, "示例蓝筹")
    assert "risk_lowvol" in ctx.scorecard_source.excerpt
    boundary = ctx.boundary()
    assert len(boundary.allowed_source_ids_for("technical_analyst", {s.source_id: s for s in ctx.sources})) > 0
