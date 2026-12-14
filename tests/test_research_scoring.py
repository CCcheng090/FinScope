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


AS_OF = datetime(2026, 7, 24)


def make_bars() -> list[DailyBar]:
    return [
        DailyBar(
            ts_code="000001.SZ", traded_at=AS_OF - timedelta(days=59 - index),
            open=10 + index * 0.1, high=10.3 + index * 0.1,
            low=9.9 + index * 0.1, close=10.1 + index * 0.1,
            volume=1000 + index * 10, source_id=f"market-{index}",
        )
        for index in range(60)
    ]


def complete_financials(**changes: object) -> FinancialSnapshot:
    values: dict[str, object] = {
        "report_period_end": datetime(2026, 3, 31), "published_at": datetime(2026, 4, 28),
        "source_id": "financial-000001-20260331", "revenue_yoy": 15.0,
        "net_profit_yoy": 18.0, "roe": 12.0, "operating_cashflow": 100.0,
        "debt_to_asset": 45.0,
    }
    values.update(changes)
    return FinancialSnapshot(**values)


def verified_valuation() -> ValuationSnapshot:
    return ValuationSnapshot(
        ts_code="000001.SZ", as_of=AS_OF, source_ids=("valuation-000001",),
        pe_ttm=20, pb=4, industry_name="食品饮料",
        industry_pe_percentile=0.2, industry_pb_percentile=0.2,
        valuation_method="tushare_daily_basic_exact_industry",
        valuation_method_version="v1",
        pe_peer_count=10,
        pb_peer_count=10,
        peer_evidence_source_id="valuation-000001",
    )


def verified_event() -> VerifiedEvent:
    return VerifiedEvent(
        event_id="official-event", ts_code="000001.SZ", kind="official_announcement",
        title="已验证公告", occurred_at=AS_OF, source_id="official-event-source",
        severity="positive",
        deterministic_impact="positive",
        impact_rule_version="announcement-impact-v1",
    )


def test_complete_non_financial_data_can_become_deep_research_candidate() -> None:
    card = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=make_bars(), financial_snapshot=complete_financials(),
        valuation_snapshot=verified_valuation(), verified_events=[verified_event()],
    )

    assert card.coverage_rate == 1.0
    assert card.rating in {AttentionRating.STRONG_BULL, AttentionRating.BULL}
    assert card.deep_research_eligible is True


def test_missing_required_non_financial_field_caps_rating_below_strong_bull() -> None:
    card = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=make_bars(), financial_snapshot=complete_financials(roe=None),
        valuation_snapshot=verified_valuation(), verified_events=[verified_event()],
    )

    assert card.factor_scores["fundamental"] is None
    assert "ROE" in card.data_gaps
    assert card.coverage_rate == 0.70
    assert card.rating is AttentionRating.BULL


def test_financial_industry_is_transparently_capped_until_template_exists() -> None:
    card = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.FINANCIAL,
        bars=make_bars(), valuation_snapshot=verified_valuation(), verified_events=[verified_event()],
    )

    assert "金融行业基本面模板未覆盖" in card.data_gaps
    assert card.coverage_rate == 0.70
    assert card.rating is AttentionRating.BULL


def test_verified_hard_risk_overrides_scores_and_coverage() -> None:
    card = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=make_bars(), financial_snapshot=complete_financials(),
        valuation_snapshot=verified_valuation(), verified_events=[verified_event()],
        hard_risks=[HardRiskFlag(code="st", label="ST/退市风险", source_id="announcement-1")],
    )

    assert card.hard_risk_triggered is True
    assert card.rating is AttentionRating.STRONG_BEAR
    assert card.deep_research_eligible is False


def test_stale_financial_report_is_coverage_gap_not_a_negative_claim() -> None:
    card = build_scorecard(
        ts_code="000001.SZ", as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=make_bars(), financial_snapshot=complete_financials(report_period_end=datetime(2025, 1, 1)),
        valuation_snapshot=verified_valuation(), verified_events=[verified_event()],
    )

    assert any("财报已超过" in item for item in card.data_gaps)
    assert card.factor_scores["fundamental"] is None
    assert card.rating is AttentionRating.BULL
