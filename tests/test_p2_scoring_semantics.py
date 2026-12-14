from datetime import datetime, timedelta

from finscope.data import DailyBar
from finscope.research import AttentionRating, FinancialSnapshot, IndustryKind, ValuationSnapshot, VerifiedEvent, build_scorecard


NOW = datetime(2026, 7, 25)


def bars():
    return [DailyBar(ts_code="600519.SH", traded_at=NOW-timedelta(days=59-i), open=10+i/10, high=10.2+i/10, low=9.9+i/10, close=10.1+i/10, volume=1000+i, source_id=f"m{i}") for i in range(60)]


def financial(**changes):
    values=dict(report_period_end=datetime(2026,6,30),published_at=NOW,source_id="fin",revenue_yoy=30,net_profit_yoy=30,roe=20,operating_cashflow=1,debt_to_asset=30)
    values.update(changes); return FinancialSnapshot(**values)


def official_event():
    return VerifiedEvent(event_id="event",ts_code="600519.SH",kind="official_announcement",title="已验证公告",occurred_at=NOW,source_id="event-source",severity="positive",deterministic_impact="positive",impact_rule_version="announcement-impact-v1")


def test_missing_fundamental_shrinks_toward_neutral_and_caps_below_strong_bull():
    card=build_scorecard(ts_code="600519.SH",as_of=NOW,industry_kind=IndustryKind.NON_FINANCIAL,bars=bars())
    assert card.score > 50
    assert card.coverage_rate == 0.5
    assert card.rating is AttentionRating.BULL
    assert card.factor_statuses["fundamental"].value in {"missing","not_covered"}


def test_raw_pe_pb_without_percentile_does_not_score_valuation():
    value=ValuationSnapshot(ts_code="600519.SH",as_of=NOW,source_ids=("val",),pe_ttm=10,pb=2,industry_name="食品饮料")
    card=build_scorecard(ts_code="600519.SH",as_of=NOW,industry_kind=IndustryKind.NON_FINANCIAL,bars=bars(),financial_snapshot=financial(),valuation_snapshot=value)
    assert card.factor_scores["valuation"] is None
    assert card.factor_statuses["valuation"].value == "not_covered"


def test_legacy_percentile_fields_without_audit_contract_do_not_score_valuation():
    value=ValuationSnapshot(ts_code="600519.SH",as_of=NOW,source_ids=("val",),pe_ttm=10,pb=2,industry_name="食品饮料",industry_pe_percentile=.1,industry_pb_percentile=.2)
    card=build_scorecard(ts_code="600519.SH",as_of=NOW,industry_kind=IndustryKind.NON_FINANCIAL,bars=bars(),financial_snapshot=financial(),valuation_snapshot=value,verified_events=[official_event()])
    assert card.factor_scores["valuation"] is None
    assert card.coverage_rate == 0.8


def test_audited_percentile_contributes_valuation_and_80_percent_coverage_allows_high_rating():
    value=ValuationSnapshot(ts_code="600519.SH",as_of=NOW,source_ids=("val",),pe_ttm=10,pb=2,industry_name="食品饮料",industry_pe_percentile=.1,industry_pb_percentile=.2,valuation_method="tushare_daily_basic_exact_industry",valuation_method_version="v1",pe_peer_count=10,pb_peer_count=10,peer_evidence_source_id="val")
    card=build_scorecard(ts_code="600519.SH",as_of=NOW,industry_kind=IndustryKind.NON_FINANCIAL,bars=bars(),financial_snapshot=financial(),valuation_snapshot=value,verified_events=[official_event()])
    assert card.coverage_rate == 1.0
    assert card.rating in {AttentionRating.BULL, AttentionRating.STRONG_BULL}
