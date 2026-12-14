"""TDD tests for attention-v3 five-tier directional scoring and 3-strategy weights."""

from __future__ import annotations

from datetime import datetime, timedelta

from finscope.data import DailyBar
from finscope.research import (
    AttentionRating,
    FinancialSnapshot,
    HardRiskFlag,
    IndustryKind,
    RATING_LABELS,
    ResearchScorecard,
    ResearchStyle,
    ScorecardResearchBoundary,
    ValuationSnapshot,
    VerifiedEvent,
    build_scorecard,
)
from finscope.research.scoring import STRATEGY_WEIGHTS, compute_strategy_score


AS_OF = datetime(2026, 12, 8)


def _bars_from_closes(closes: list[float], ts_code: str = "000001.SZ") -> list[DailyBar]:
    n = len(closes)
    out: list[DailyBar] = []
    for i, c in enumerate(closes):
        prev = closes[i - 1] if i > 0 else c
        out.append(
            DailyBar(
                ts_code=ts_code,
                traded_at=AS_OF - timedelta(days=n - 1 - i),
                open=prev,
                high=max(c, prev) * 1.015,
                low=min(c, prev) * 0.985,
                close=c,
                volume=100_000.0 + i * 500.0,
                source_id=f"mkt-{i}",
            )
        )
    return out


def _strong_financials() -> FinancialSnapshot:
    return FinancialSnapshot(
        report_period_end=datetime(2026, 9, 30),
        published_at=datetime(2026, 10, 28),
        source_id="fin-strong",
        revenue_yoy=30.0,
        net_profit_yoy=35.0,
        roe=20.0,
        operating_cashflow=500.0,
        debt_to_asset=30.0,
    )


def _weak_financials() -> FinancialSnapshot:
    return FinancialSnapshot(
        report_period_end=datetime(2026, 9, 30),
        published_at=datetime(2026, 10, 28),
        source_id="fin-weak",
        revenue_yoy=-15.0,
        net_profit_yoy=-25.0,
        roe=2.0,
        operating_cashflow=-100.0,
        debt_to_asset=85.0,
    )


def _valuation(pe_pct: float, pb_pct: float, ts_code: str = "000001.SZ") -> ValuationSnapshot:
    return ValuationSnapshot(
        ts_code=ts_code,
        as_of=AS_OF,
        source_ids=("val-src",),
        pe_ttm=15.0,
        pb=2.0,
        industry_name="电子",
        industry_pe_percentile=pe_pct,
        industry_pb_percentile=pb_pct,
        valuation_method="sina_hq_node_exact_industry",
        valuation_method_version="v1",
        pe_peer_count=20,
        pb_peer_count=20,
        peer_evidence_source_id="val-src",
    )


def _official_event(impact: str, idx: int = 1, ts_code: str = "000001.SZ") -> VerifiedEvent:
    return VerifiedEvent(
        event_id=f"evt-{impact}-{idx}",
        ts_code=ts_code,
        kind="official_announcement",
        title=f"已验证公告-{idx}",
        occurred_at=AS_OF,
        source_id=f"evt-src-{idx}",
        verified=True,
        severity=impact,
        deterministic_impact=impact,
        impact_rule_version="announcement-impact-v1",
    )


def test_five_tier_labels_and_thresholds() -> None:
    assert RATING_LABELS[AttentionRating.STRONG_BULL] == "强烈看多"
    assert RATING_LABELS[AttentionRating.BULL] == "看多"
    assert RATING_LABELS[AttentionRating.NEUTRAL] == "中立"
    assert RATING_LABELS[AttentionRating.BEAR] == "看空"
    assert RATING_LABELS[AttentionRating.STRONG_BEAR] == "强烈看空"

    # Full coverage: exact 75 / 55 / 45 / 25 boundaries
    _, score_sb, _, rating_sb, elig_sb = compute_strategy_score(
        style=ResearchStyle.BALANCED, technical_score=80.0, fundamental_score=80.0, valuation_score=80.0
    )
    assert score_sb == 80.0 and rating_sb is AttentionRating.STRONG_BULL and elig_sb is True

    _, score_b, _, rating_b, elig_b = compute_strategy_score(
        style=ResearchStyle.BALANCED, technical_score=65.0, fundamental_score=65.0, valuation_score=65.0
    )
    assert score_b == 65.0 and rating_b is AttentionRating.BULL and elig_b is True

    _, score_n, _, rating_n, elig_n = compute_strategy_score(
        style=ResearchStyle.BALANCED, technical_score=50.0, fundamental_score=50.0, valuation_score=50.0
    )
    assert score_n == 50.0 and rating_n is AttentionRating.NEUTRAL and elig_n is False

    _, score_br, _, rating_br, elig_br = compute_strategy_score(
        style=ResearchStyle.BALANCED, technical_score=35.0, fundamental_score=35.0, valuation_score=35.0
    )
    assert score_br == 35.0 and rating_br is AttentionRating.BEAR and elig_br is False

    _, score_sbr, _, rating_sbr, elig_sbr = compute_strategy_score(
        style=ResearchStyle.BALANCED, technical_score=15.0, fundamental_score=15.0, valuation_score=15.0
    )
    assert score_sbr == 15.0 and rating_sbr is AttentionRating.STRONG_BEAR and elig_sbr is False


def test_neutral_50_shrinkage_prevents_sub_new_ipo_arbitrage() -> None:
    # 17-day IPO with strong fundamentals but insufficient technical history (<20 bars)
    ipo_bars = _bars_from_closes([20.0 + i * 0.5 for i in range(17)])
    card = build_scorecard(
        ts_code="000001.SZ",
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=ipo_bars,
        financial_snapshot=_strong_financials(),
    )

    assert card.factor_scores["technical"] is None
    assert card.coverage_rate == 0.30
    # Neutral-50 shrinkage: 0.30 * 96 + 0.70 * 50 = 63.8 (not 96!)
    assert 60.0 <= card.score <= 66.0
    assert card.rating is AttentionRating.NEUTRAL
    assert card.deep_research_eligible is False


def test_three_strategies_separate_momentum_and_value_stocks() -> None:
    assert STRATEGY_WEIGHTS[ResearchStyle.BALANCED] == {"technical": 50, "fundamental": 30, "valuation": 20}
    assert STRATEGY_WEIGHTS[ResearchStyle.MOMENTUM] == {"technical": 75, "fundamental": 15, "valuation": 10}
    assert STRATEGY_WEIGHTS[ResearchStyle.VALUE] == {"technical": 25, "fundamental": 45, "valuation": 30}

    uptrend = _bars_from_closes([10.0 * (1.003 ** i) for i in range(120)])
    downtrend = _bars_from_closes([50.0 * (0.995 ** i) for i in range(120)])

    # Momentum stock: strong uptrend, weak financials, expensive valuation
    m_mom = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=uptrend, financial_snapshot=_weak_financials(), valuation_snapshot=_valuation(0.9, 0.9),
        style=ResearchStyle.MOMENTUM,
    )
    m_bal = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=uptrend, financial_snapshot=_weak_financials(), valuation_snapshot=_valuation(0.9, 0.9),
        style=ResearchStyle.BALANCED,
    )
    m_val = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=uptrend, financial_snapshot=_weak_financials(), valuation_snapshot=_valuation(0.9, 0.9),
        style=ResearchStyle.VALUE,
    )
    assert m_mom.score > m_bal.score > m_val.score

    # Value stock: downtrend, strong financials, dirt-cheap valuation
    v_val = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=downtrend, financial_snapshot=_strong_financials(), valuation_snapshot=_valuation(0.05, 0.05),
        style=ResearchStyle.VALUE,
    )
    v_bal = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=downtrend, financial_snapshot=_strong_financials(), valuation_snapshot=_valuation(0.05, 0.05),
        style=ResearchStyle.BALANCED,
    )
    v_mom = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=downtrend, financial_snapshot=_strong_financials(), valuation_snapshot=_valuation(0.05, 0.05),
        style=ResearchStyle.MOMENTUM,
    )
    assert v_val.score > v_bal.score > v_mom.score


def test_sparse_event_impulse_adds_clamped_delta_without_diluting_coverage() -> None:
    uptrend = _bars_from_closes([10.0 * (1.003 ** i) for i in range(120)])
    base = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=uptrend, financial_snapshot=_strong_financials(), valuation_snapshot=_valuation(0.4, 0.4),
        verified_events=[],
    )
    assert base.coverage_rate == 1.0  # sparse events never reduce coverage below 100%

    with_one_pos = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=uptrend, financial_snapshot=_strong_financials(), valuation_snapshot=_valuation(0.4, 0.4),
        verified_events=[_official_event("positive", 1)],
    )
    assert round(with_one_pos.score - base.score, 2) == 8.0
    assert with_one_pos.factor_details["event"]["delta"] == 8.0

    with_three_neg = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=uptrend, financial_snapshot=_strong_financials(), valuation_snapshot=_valuation(0.4, 0.4),
        verified_events=[_official_event("negative", i) for i in range(3)],
    )
    assert round(base.score - with_three_neg.score, 2) == 15.0  # clamped at -15
    assert with_three_neg.factor_details["event"]["delta"] == -15.0


def test_hard_risk_forces_strong_bear_and_embeds_compact_tv_votes() -> None:
    uptrend = _bars_from_closes([10.0 * (1.003 ** i) for i in range(120)])
    card = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=uptrend, financial_snapshot=_strong_financials(), valuation_snapshot=_valuation(0.2, 0.2),
        hard_risks=[HardRiskFlag(code="st", label="ST/退市风险", source_id="ann-1")],
    )
    assert card.hard_risk_triggered is True
    assert card.rating is AttentionRating.STRONG_BEAR
    assert card.deep_research_eligible is False

    tech_details = card.factor_details["technical"]
    for key in ("osc_bull", "osc_neutral", "osc_bear", "ma_bull", "ma_neutral", "ma_bear", "tv_bull", "tv_rating"):
        assert key in tech_details


def test_legacy_v2_scorecard_archive_remains_deserializable_with_same_fingerprint() -> None:
    legacy_card = ResearchScorecard(
        ts_code="002261.SZ",
        as_of=AS_OF,
        style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.NON_FINANCIAL,
        score=45.7,
        rating=AttentionRating.WATCH,
        coverage_rate=0.75,
        factor_scores={"fundamental": 60.0, "valuation": 40.0, "technical": 35.0, "event": None},
        hard_risk_triggered=False,
        policy_version="attention-v2",
        deep_research_eligible=False,
    )
    boundary = ScorecardResearchBoundary.create(
        scorecard=legacy_card,
        scorecard_id="legacy-card-1",
    )
    reloaded = ScorecardResearchBoundary.model_validate_json(boundary.model_dump_json())
    assert reloaded.fingerprint == boundary.fingerprint
    assert reloaded.scorecard.rating is AttentionRating.WATCH

    # Legacy hard-risk card using AttentionRating.AVOID also remains valid
    legacy_avoid = ResearchScorecard(
        ts_code="002261.SZ",
        as_of=AS_OF,
        style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.NON_FINANCIAL,
        score=20.0,
        rating=AttentionRating.AVOID,
        coverage_rate=0.75,
        factor_scores={"fundamental": 20.0, "valuation": 20.0, "technical": 20.0, "event": None},
        hard_risk_triggered=True,
        policy_version="attention-v2",
        deep_research_eligible=False,
    )
    assert legacy_avoid.rating is AttentionRating.AVOID
