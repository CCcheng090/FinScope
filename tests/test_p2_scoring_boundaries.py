"""Acceptance tests for P2 deterministic scoring boundaries (attention-v3).

Balanced core weights are technical=50 / fundamental=30 / valuation=20 (events act
as a bounded [-15, +15] impulse modifier rather than diluting coverage).
Coverage guardrails cap bullish ratings at NEUTRAL below 50% (or when technical
is missing), cap at BULL below 75%, and unlock STRONG_BULL at >= 75%.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from finscope.data import DailyBar
from finscope.research import (
    AttentionRating,
    FinancialSnapshot,
    HardRiskFlag,
    IndustryKind,
    ValuationSnapshot,
    VerifiedEvent,
    build_scorecard,
)


AS_OF = datetime(2026, 7, 25)
TS_CODE = "600519.SH"


def complete_financials() -> FinancialSnapshot:
    return FinancialSnapshot(
        report_period_end=datetime(2026, 6, 30),
        published_at=AS_OF,
        source_id="financial-source",
        revenue_yoy=30,
        net_profit_yoy=30,
        roe=20,
        operating_cashflow=1,
        debt_to_asset=30,
    )


def strong_bars() -> list[DailyBar]:
    return [
        DailyBar(
            ts_code=TS_CODE,
            traded_at=AS_OF - timedelta(days=59 - index),
            open=10 + index / 10,
            high=10.2 + index / 10,
            low=9.9 + index / 10,
            close=10.1 + index / 10,
            volume=1_000 + index,
            source_id=f"market-source-{index}",
        )
        for index in range(60)
    ]


def high_percentile_valuation() -> ValuationSnapshot:
    return ValuationSnapshot(
        ts_code=TS_CODE,
        as_of=AS_OF,
        source_ids=("valuation-source",),
        pe_ttm=10,
        pb=2,
        industry_name="食品饮料",
        industry_pe_percentile=0,
        industry_pb_percentile=0,
        valuation_method="tushare_daily_basic_exact_industry",
        valuation_method_version="v1",
        pe_peer_count=10,
        pb_peer_count=10,
        peer_evidence_source_id="valuation-source",
    )


def verified_official_positive_event() -> VerifiedEvent:
    return VerifiedEvent(
        event_id="official-positive-event",
        ts_code=TS_CODE,
        kind="official_announcement",
        title="已验证利好公告",
        occurred_at=AS_OF,
        source_id="official-positive-source",
        verified=True,
        severity="positive",
        deterministic_impact="positive",
        impact_rule_version="announcement-impact-v1",
    )


def test_exact_fifty_percent_coverage_with_technical_allows_bull_but_not_strong_bull() -> None:
    """50% technical coverage (even with score >= 75 via event impulse) caps at BULL."""

    card = build_scorecard(
        ts_code=TS_CODE,
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=strong_bars(),
        verified_events=[
            verified_official_positive_event(),
            VerifiedEvent(
                event_id="official-positive-event-2",
                ts_code=TS_CODE,
                kind="official_announcement",
                title="已验证利好公告2",
                occurred_at=AS_OF,
                source_id="official-positive-source-2",
                verified=True,
                severity="positive",
                deterministic_impact="positive",
                impact_rule_version="announcement-impact-v1",
            ),
        ],
    )

    assert card.coverage_rate == 0.50
    assert card.score >= 75
    assert card.factor_statuses["technical"].value == "available"
    assert card.factor_statuses["event"].value == "available"
    assert card.rating is AttentionRating.BULL
    assert card.deep_research_eligible is True


def test_missing_technical_with_fundamental_and_valuation_is_capped_at_neutral() -> None:
    """50% fundamental+valuation without technical bars stays capped at NEUTRAL."""

    card = build_scorecard(
        ts_code=TS_CODE,
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=[],
        financial_snapshot=complete_financials(),
        valuation_snapshot=high_percentile_valuation(),
    )

    assert card.coverage_rate == 0.50
    assert card.factor_scores["technical"] is None
    assert card.rating is AttentionRating.NEUTRAL
    assert card.deep_research_eligible is False


def test_exact_eighty_percent_coverage_allows_strong_bull() -> None:
    """50% technical + 30% fundamental is 80% (>= 75%), unlocking STRONG_BULL."""

    card = build_scorecard(
        ts_code=TS_CODE,
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=strong_bars(),
        financial_snapshot=complete_financials(),
        verified_events=[verified_official_positive_event()],
    )

    assert card.coverage_rate == 0.80
    assert card.score >= 75
    assert card.rating is AttentionRating.STRONG_BULL
    assert card.deep_research_eligible is True
    assert "official-positive-source" in card.source_ids


def test_coverage_below_seventy_five_percent_is_capped_at_bull() -> None:
    """70% (50% technical + 20% valuation) is below 75% and caps at BULL even when score >= 75."""

    card = build_scorecard(
        ts_code=TS_CODE,
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=strong_bars(),
        valuation_snapshot=high_percentile_valuation(),
        verified_events=[verified_official_positive_event()],
    )

    assert card.coverage_rate == 0.70
    assert card.score >= 75
    assert card.rating is AttentionRating.BULL
    assert card.deep_research_eligible is True


def test_verified_positive_official_event_becomes_a_scored_event_with_source() -> None:
    card = build_scorecard(
        ts_code=TS_CODE,
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=[],
        financial_snapshot=complete_financials(),
        verified_events=[verified_official_positive_event()],
    )

    assert card.factor_statuses["event"].value == "available"
    assert card.factor_scores["event"] == 58.0
    assert card.factor_details["event"]["delta"] == 8.0
    assert "official-positive-source" in card.source_ids


def test_verified_news_with_positive_label_is_not_covered() -> None:
    event = VerifiedEvent(
        event_id="ordinary-news-event",
        ts_code=TS_CODE,
        kind="news",
        title="普通媒体报道",
        occurred_at=AS_OF,
        source_id="ordinary-news-source",
        verified=True,
        severity="positive",
    )

    card = build_scorecard(
        ts_code=TS_CODE,
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=[],
        financial_snapshot=complete_financials(),
        verified_events=[event],
    )

    assert card.factor_statuses["event"].value == "not_covered"
    assert card.factor_scores["event"] is None


def test_unverified_official_positive_event_is_not_covered() -> None:
    event = VerifiedEvent(
        event_id="unverified-official-event",
        ts_code=TS_CODE,
        kind="official_announcement",
        title="未验证的利好公告",
        occurred_at=AS_OF,
        source_id="unverified-official-source",
        verified=False,
        severity="positive",
    )

    card = build_scorecard(
        ts_code=TS_CODE,
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=[],
        financial_snapshot=complete_financials(),
        verified_events=[event],
    )

    assert card.factor_statuses["event"].value == "not_covered"
    assert card.factor_scores["event"] is None


def test_verified_official_event_without_deterministic_impact_is_not_covered() -> None:
    event = VerifiedEvent(
        event_id="official-without-impact",
        ts_code=TS_CODE,
        kind="official_announcement",
        title="无确定性影响结论的公告",
        occurred_at=AS_OF,
        source_id="official-without-impact-source",
        verified=True,
    )

    card = build_scorecard(
        ts_code=TS_CODE,
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=[],
        financial_snapshot=complete_financials(),
        verified_events=[event],
    )

    assert card.factor_statuses["event"].value == "not_covered"
    assert card.factor_scores["event"] is None
    assert "事件缺少确定性影响及规则版本，不计入事件评分" in card.data_gaps


def test_empty_event_input_discloses_event_factor_is_not_covered() -> None:
    """No event evidence is a coverage gap, never a negative event claim."""

    card = build_scorecard(
        ts_code=TS_CODE,
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=[],
        financial_snapshot=complete_financials(),
        verified_events=[],
    )

    assert card.factor_statuses["event"].value == "not_covered"
    assert card.factor_scores["event"] is None
    assert "事件数据未覆盖或无可验证公告，事件因子未覆盖" in card.data_gaps


def test_legacy_severity_without_a_deterministic_impact_contract_is_not_scored() -> None:
    """Legacy sentiment labels must not silently become deterministic evidence."""

    event = VerifiedEvent(
        event_id="legacy-severity-only",
        ts_code=TS_CODE,
        kind="official_announcement",
        title="仅有旧版情绪标签的公告",
        occurred_at=AS_OF,
        source_id="legacy-severity-source",
        verified=True,
        severity="positive",
    )

    card = build_scorecard(
        ts_code=TS_CODE,
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=[],
        financial_snapshot=complete_financials(),
        verified_events=[event],
    )

    assert card.factor_statuses["event"].value == "not_covered"
    assert card.factor_scores["event"] is None
    assert "legacy-severity-source" not in card.source_ids
    assert "事件缺少确定性影响及规则版本，不计入事件评分" in card.data_gaps


def test_verified_severe_hard_risk_unconditionally_forces_avoid_with_source() -> None:
    card = build_scorecard(
        ts_code=TS_CODE,
        as_of=AS_OF,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=[],
        financial_snapshot=complete_financials(),
        valuation_snapshot=high_percentile_valuation(),
        verified_events=[verified_official_positive_event()],
        hard_risks=[
            HardRiskFlag(
                code="verified-major-negative-announcement",
                label="已验证重大负面公告",
                source_id="hard-risk-source",
            )
        ],
    )

    assert card.hard_risk_triggered is True
    assert card.rating is AttentionRating.STRONG_BEAR
    assert card.deep_research_eligible is False
    assert "hard-risk-source" in card.source_ids
