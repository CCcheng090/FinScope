from __future__ import annotations

from datetime import datetime

import pytest

from finscope.models import SourceReference
from finscope.research import (
    FactAvailability,
    FactDomain,
    FinancialSnapshot,
    IndustryKind,
    IndustryProfile,
    SourceStatus,
    ValuationSnapshot,
)
from finscope.services.fundamental_research_facts import (
    build_fundamental_research_evidence,
)


AS_OF = datetime(2026, 7, 28, 15, 0)


def _sources() -> tuple[SourceReference, ...]:
    return (
        SourceReference(
            source_id="financial-000001-20260331", source_type="financial",
            title="平安银行 2026 年一季报", published_at=datetime(2026, 4, 30),
        ),
        SourceReference(
            source_id="valuation-000001-20260728", source_type="financial",
            title="平安银行估值快照", published_at=AS_OF,
        ),
        SourceReference(
            source_id="industry-000001", source_type="financial",
            title="行业分类", published_at=AS_OF,
        ),
    )


def _statuses() -> tuple[SourceStatus, ...]:
    return (
        SourceStatus(
            ts_code="000001.SZ", domain=FactDomain.FINANCIAL, provider="Tushare",
            endpoint="fina_indicator", availability=FactAvailability.AVAILABLE,
            checked_at=AS_OF, as_of=datetime(2026, 3, 31),
            source_ids=("financial-000001-20260331",),
        ),
        SourceStatus(
            ts_code="000001.SZ", domain=FactDomain.VALUATION, provider="AKShare",
            endpoint="stock_a_indicator", availability=FactAvailability.AVAILABLE,
            checked_at=AS_OF, as_of=AS_OF,
            source_ids=("valuation-000001-20260728",),
        ),
        SourceStatus(
            ts_code="000001.SZ", domain=FactDomain.INDUSTRY, provider="Tushare",
            endpoint="stock_basic", availability=FactAvailability.AVAILABLE,
            checked_at=AS_OF, as_of=AS_OF, source_ids=("industry-000001",),
        ),
    )


def test_fundamental_snapshot_contains_cached_financial_valuation_and_coverage() -> None:
    financial = FinancialSnapshot(
        report_period_end=datetime(2026, 3, 31), published_at=datetime(2026, 4, 30),
        source_id="financial-000001-20260331", revenue_yoy=24.79,
        net_profit_yoy=101.9, roe=10.02, operating_cashflow=3_000_000,
        operating_cashflow_unit="CNY", debt_to_asset=51.37, net_profit_margin=25.55,
        gross_profit_margin=36.33, current_ratio=1.34, quick_ratio=1.06, cash_ratio=0.81,
    )
    valuation = ValuationSnapshot(
        ts_code="000001.SZ", as_of=AS_OF, source_ids=("valuation-000001-20260728",),
        pe_ttm=16.27, pb=4.28, industry_pe_percentile=0.0,
        industry_pb_percentile=0.44,
    )
    industry = IndustryProfile(
        ts_code="000001.SZ", industry_name="软件服务",
        industry_kind=IndustryKind.NON_FINANCIAL, source_id="industry-000001", updated_at=AS_OF,
    )

    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=financial, valuation=valuation,
        industry=industry, statuses=_statuses(), sources=_sources(), as_of=AS_OF,
    )

    assert evidence.snapshot.profitability.roe == 10.02
    assert evidence.snapshot.valuation.pe_ttm == 16.27
    assert evidence.snapshot.coverage.profitability.state == "可用"
    assert evidence.snapshot.coverage.valuation.state == "部分可用"
    assert evidence.snapshot.coverage.financial_health.state == "可用"
    assert evidence.snapshot.coverage.industry_template.state == "可用"
    assert evidence.snapshot.coverage.reporting_period.state == "可用"
    assert evidence.source.source_id.startswith("derived-fundamental-")
    assert "P/E(TTM)=16.27" in evidence.source.excerpt
    assert evidence.raw_sources == _sources()


def test_missing_or_stale_financial_data_is_disclosed_not_zero_filled() -> None:
    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=None, valuation=None, industry=None,
        statuses=(), sources=(), as_of=AS_OF,
    )

    assert evidence.snapshot.profitability.roe is None
    assert evidence.snapshot.coverage.profitability.state == "未覆盖"
    assert "财务快照未覆盖" in evidence.data_gaps
    assert evidence.snapshot.valuation.pe_ttm is None
    assert "0" not in evidence.source.excerpt.split("P/E(TTM)=", 1)[1].split("；", 1)[0]


def test_stale_report_period_and_unverified_industry_are_independent_coverage_gaps() -> None:
    financial = FinancialSnapshot(
        report_period_end=datetime(2025, 1, 1), published_at=datetime(2025, 2, 1),
        source_id="financial-000001-20250101", revenue_yoy=1, net_profit_yoy=1,
        roe=1, operating_cashflow=1, debt_to_asset=1,
    )
    industry = IndustryProfile(
        ts_code="000001.SZ", industry_name="未知行业", industry_kind=IndustryKind.UNKNOWN,
        source_id="industry-000001", updated_at=AS_OF, source_verified=False,
    )
    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=financial, valuation=None, industry=industry,
        statuses=(), sources=(SourceReference(
            source_id="financial-000001-20250101", source_type="financial",
            title="历史财报", published_at=datetime(2025, 2, 1),
        ),), as_of=AS_OF,
    )

    assert evidence.snapshot.coverage.reporting_period.state == "时效不足"
    assert evidence.snapshot.coverage.industry_template.state == "未覆盖"
    assert "财报数据已超过180天时效" in evidence.data_gaps


def test_unverified_valuation_is_disclosed_with_coverage_reason_in_frozen_source() -> None:
    valuation = ValuationSnapshot(
        ts_code="000001.SZ", as_of=AS_OF, source_ids=(), pe_ttm=16.27,
        source_verified=False,
    )

    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=None, valuation=valuation, industry=None,
        statuses=(), sources=(), as_of=AS_OF,
    )

    assert evidence.snapshot.coverage.valuation.state == "来源不可验证"
    assert "估值来源不可验证" in evidence.data_gaps
    assert "估值:来源不可验证(估值来源不可验证)" in evidence.source.excerpt


def test_unavailable_industry_status_overrides_cached_profile_and_is_disclosed() -> None:
    industry = IndustryProfile(
        ts_code="000001.SZ", industry_name="软件服务",
        industry_kind=IndustryKind.NON_FINANCIAL, source_id="industry-000001", updated_at=AS_OF,
    )
    unavailable = SourceStatus(
        ts_code="000001.SZ", domain=FactDomain.INDUSTRY, provider="Tushare",
        endpoint="stock_basic", availability=FactAvailability.UNAVAILABLE, checked_at=AS_OF,
    )

    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=None, valuation=None, industry=industry,
        statuses=(unavailable,), sources=(), as_of=AS_OF,
    )

    assert evidence.snapshot.coverage.industry_template.state == "来源不可用"
    assert "行业分类来源不可用" in evidence.data_gaps
    assert "行业模板:来源不可用(行业分类来源不可用)" in evidence.source.excerpt


def test_unavailable_industry_source_is_not_downgraded_to_uncovered_when_profile_is_absent() -> None:
    unavailable = SourceStatus(
        ts_code="000001.SZ", domain=FactDomain.INDUSTRY, provider="Tushare",
        endpoint="stock_basic", availability=FactAvailability.UNAVAILABLE, checked_at=AS_OF,
    )

    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=None, valuation=None, industry=None,
        statuses=(unavailable,), sources=(), as_of=AS_OF,
    )

    assert evidence.snapshot.coverage.industry_template.state == "来源不可用"
    assert "行业分类来源不可用" in evidence.data_gaps
    assert "行业模板:来源不可用(行业分类来源不可用)" in evidence.source.excerpt


def test_evidence_filters_irrelevant_sources_rejects_conflicts_and_copies_snapshot() -> None:
    sources = _sources() + (
        SourceReference(source_id="irrelevant", source_type="news", title="无关新闻", published_at=AS_OF),
    )
    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=None, valuation=None, industry=None,
        statuses=(), sources=sources, as_of=AS_OF,
    )

    assert evidence.raw_sources == ()
    conflicting = (
        SourceReference(source_id="financial-000001-20260331", source_type="financial", title="版本 A", published_at=AS_OF),
        SourceReference(source_id="financial-000001-20260331", source_type="financial", title="版本 B", published_at=AS_OF),
    )
    financial = FinancialSnapshot(
        report_period_end=datetime(2026, 3, 31), published_at=datetime(2026, 4, 30),
        source_id="financial-000001-20260331",
    )
    with pytest.raises(ValueError, match="冲突"):
        build_fundamental_research_evidence(
            ts_code="000001.SZ", financial=financial, valuation=None, industry=None,
            statuses=(), sources=conflicting, as_of=AS_OF,
        )


def test_non_finite_cached_values_are_sanitized_and_disclosed() -> None:
    financial = FinancialSnapshot(
        report_period_end=datetime(2026, 3, 31), published_at=datetime(2026, 4, 30),
        source_id="financial-000001-20260331", roe=float("nan"), revenue_yoy=float("inf"),
    )
    valuation = ValuationSnapshot(
        ts_code="000001.SZ", as_of=AS_OF, source_ids=("valuation-000001-20260728",),
        pe_ttm=float("nan"), pb=float("-inf"),
    )
    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=financial, valuation=valuation, industry=None,
        statuses=(), sources=_sources(), as_of=AS_OF,
    )

    assert evidence.snapshot.profitability.roe is None
    assert evidence.snapshot.valuation.pe_ttm is None
    assert "财务指标含非有限数值" in evidence.data_gaps
    assert "估值指标含非有限数值" in evidence.data_gaps


def test_unresolved_referenced_source_downgrades_only_its_relevant_coverage() -> None:
    financial = FinancialSnapshot(
        report_period_end=datetime(2026, 3, 31), published_at=datetime(2026, 4, 30),
        source_id="missing-financial", revenue_yoy=1, net_profit_yoy=1, roe=1,
        operating_cashflow=1, debt_to_asset=1,
    )
    valuation = ValuationSnapshot(
        ts_code="000001.SZ", as_of=AS_OF, source_ids=("valuation-000001-20260728",), pe_ttm=1,
    )
    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=financial, valuation=valuation, industry=None,
        statuses=(), sources=_sources()[1:], as_of=AS_OF,
    )

    assert evidence.snapshot.coverage.profitability.state == "来源不可用"
    assert evidence.snapshot.coverage.financial_health.state == "来源不可用"
    assert evidence.snapshot.coverage.reporting_period.state == "来源不可用"
    assert evidence.snapshot.coverage.valuation.state == "部分可用"
    assert "数据来源快照缺失：missing-financial" in evidence.data_gaps


def test_selected_available_status_source_is_required_frozen_provenance() -> None:
    valuation = ValuationSnapshot(
        ts_code="000001.SZ", as_of=AS_OF, source_ids=("valuation-000001-20260728",), pe_ttm=16.27,
    )
    status = SourceStatus(
        ts_code="000001.SZ", domain=FactDomain.VALUATION, provider="Tushare", endpoint="daily_basic",
        availability=FactAvailability.AVAILABLE, checked_at=AS_OF,
        source_ids=("valuation-000001-20260728", "selected-status-provenance"),
    )
    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=None, valuation=valuation, industry=None,
        statuses=(status,), sources=(_sources()[1],), as_of=AS_OF,
    )

    assert evidence.snapshot.coverage.valuation.state == "来源不可用"
    assert "数据来源快照缺失：selected-status-provenance" in evidence.data_gaps


def test_cross_stock_statuses_and_snapshots_are_not_used_and_latest_own_status_wins() -> None:
    own_old = SourceStatus(
        ts_code="000001.SZ", domain=FactDomain.VALUATION, provider="old", endpoint="x",
        availability=FactAvailability.UNAVAILABLE, checked_at=datetime(2026, 7, 1),
    )
    own_latest = SourceStatus(
        ts_code="000001.SZ", domain=FactDomain.VALUATION, provider="new", endpoint="x",
        availability=FactAvailability.AVAILABLE, checked_at=AS_OF,
        source_ids=("valuation-000001-20260728",),
    )
    other_stock = SourceStatus(
        ts_code="600000.SH", domain=FactDomain.VALUATION, provider="other", endpoint="x",
        availability=FactAvailability.UNAVAILABLE, checked_at=datetime(2026, 7, 29),
    )
    wrong_valuation = ValuationSnapshot(
        ts_code="600000.SH", as_of=AS_OF, source_ids=("valuation-000001-20260728",), pe_ttm=8,
    )
    wrong_industry = IndustryProfile(
        ts_code="600000.SH", industry_name="软件服务", industry_kind=IndustryKind.NON_FINANCIAL,
        source_id="industry-000001", updated_at=AS_OF,
    )
    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=None, valuation=wrong_valuation, industry=wrong_industry,
        statuses=(other_stock, own_old, own_latest), sources=_sources(), as_of=AS_OF,
    )

    assert evidence.snapshot.valuation.pe_ttm is None
    assert evidence.snapshot.coverage.valuation.state == "未覆盖"
    assert evidence.snapshot.coverage.industry_template.state == "未覆盖"
    assert "估值快照股票代码不匹配" in evidence.data_gaps
    assert "行业快照股票代码不匹配" in evidence.data_gaps


def test_raw_source_is_a_deep_frozen_copy() -> None:
    source = _sources()[0]
    financial = FinancialSnapshot(
        report_period_end=datetime(2026, 3, 31), published_at=datetime(2026, 4, 30),
        source_id=source.source_id,
    )
    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=financial, valuation=None, industry=None,
        statuses=(), sources=(source,), as_of=AS_OF,
    )

    assert evidence.raw_sources[0] == source
    assert evidence.raw_sources[0] is not source


def test_latest_same_stock_status_is_selected_over_older_and_other_stock_statuses() -> None:
    valuation = ValuationSnapshot(
        ts_code="000001.SZ", as_of=AS_OF, source_ids=("valuation-000001-20260728",), pe_ttm=16.27,
    )
    statuses = (
        SourceStatus(
            ts_code="000001.SZ", domain=FactDomain.VALUATION, provider="old", endpoint="x",
            availability=FactAvailability.UNAVAILABLE, checked_at=datetime(2026, 7, 1),
        ),
        SourceStatus(
            ts_code="600000.SH", domain=FactDomain.VALUATION, provider="other", endpoint="x",
            availability=FactAvailability.UNAVAILABLE, checked_at=datetime(2026, 7, 29),
        ),
        SourceStatus(
            ts_code="000001.SZ", domain=FactDomain.VALUATION, provider="latest", endpoint="x",
            availability=FactAvailability.AVAILABLE, checked_at=AS_OF,
            source_ids=("valuation-000001-20260728",),
        ),
    )
    evidence = build_fundamental_research_evidence(
        ts_code="000001.SZ", financial=None, valuation=valuation, industry=None,
        statuses=statuses, sources=(_sources()[1],), as_of=AS_OF,
    )

    assert evidence.snapshot.coverage.valuation.state == "部分可用"
