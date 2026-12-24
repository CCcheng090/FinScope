"""Cache-only fundamental facts for audited research packets.

This module deliberately imports no provider adapter.  It maps only snapshots,
source-status records and source references that were saved before a user chose
to generate a research brief.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from math import isfinite
from typing import Sequence

from finscope.models import SourceReference
from finscope.research import (
    FactAvailability,
    FinancialSnapshot,
    IndustryKind,
    IndustryProfile,
    SourceStatus,
    ValuationSnapshot,
)


@dataclass(frozen=True)
class CoverageState:
    state: str
    reason: str | None = None


@dataclass(frozen=True)
class ValuationFacts:
    pe_ttm: float | None
    pe_dynamic: float | None
    pe_static: float | None
    pb: float | None
    pb_mrq: float | None
    ps_mrq: float | None
    ps_ttm: float | None
    industry_pe_percentile: float | None
    industry_pb_percentile: float | None
    as_of: datetime | None
    source_ids: tuple[str, ...]


@dataclass(frozen=True)
class ProfitabilityFacts:
    revenue_yoy: float | None
    net_profit_yoy: float | None
    roe: float | None
    net_profit_margin: float | None
    gross_profit_margin: float | None


@dataclass(frozen=True)
class FinancialHealthFacts:
    operating_cashflow: float | None
    operating_cashflow_unit: str | None
    debt_to_asset: float | None
    current_ratio: float | None
    quick_ratio: float | None
    cash_ratio: float | None


@dataclass(frozen=True)
class IndustryTemplateFacts:
    industry_name: str | None
    industry_kind: str | None
    updated_at: datetime | None
    source_id: str | None


@dataclass(frozen=True)
class FundamentalCoverageFacts:
    valuation: CoverageState
    profitability: CoverageState
    financial_health: CoverageState
    industry_template: CoverageState
    reporting_period: CoverageState


@dataclass(frozen=True)
class FundamentalSnapshot:
    ts_code: str
    as_of: datetime
    reporting_period_end: datetime | None
    report_published_at: datetime | None
    valuation: ValuationFacts
    profitability: ProfitabilityFacts
    financial_health: FinancialHealthFacts
    industry_template: IndustryTemplateFacts
    coverage: FundamentalCoverageFacts
    data_gaps: tuple[str, ...]


@dataclass(frozen=True)
class FundamentalResearchEvidence:
    snapshot: FundamentalSnapshot
    source: SourceReference
    raw_sources: tuple[SourceReference, ...]
    data_gaps: tuple[str, ...]

    @property
    def sources(self) -> tuple[SourceReference, ...]:
        seen: set[str] = set()
        return tuple(
            item for item in (self.source, *self.raw_sources)
            if not (item.source_id in seen or seen.add(item.source_id))
        )

    @property
    def source_ids(self) -> tuple[str, ...]:
        return tuple(item.source_id for item in self.sources)

    @property
    def archival_snapshot_json(self) -> str:
        return json.dumps(asdict(self.snapshot), ensure_ascii=False, default=lambda value: value.isoformat())

    @property
    def supplemental_source_ids_by_agent(self) -> dict[str, tuple[str, ...]]:
        return {"fundamental_analyst": self.source_ids}


def _dedupe(items: Sequence[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(item for item in items if item))


def _availability(statuses: Sequence[SourceStatus], domain: str, ts_code: str) -> SourceStatus | None:
    matches = [item for item in statuses if item.ts_code == ts_code and item.domain.value == domain]
    if not matches:
        return None
    return max(matches, key=lambda item: item.checked_at)


def _status_reason(status: SourceStatus | None, fallback: str) -> str:
    if status is None:
        return fallback
    mapping = {
        FactAvailability.UNAVAILABLE: "来源不可用",
        FactAvailability.PERMISSION_DENIED: "来源权限不足",
        FactAvailability.NOT_COVERED: "来源未覆盖",
        FactAvailability.INVALID: "来源数据无效",
        FactAvailability.EMPTY: "来源未返回数据",
        FactAvailability.STALE: "来源数据时效不足",
    }
    return mapping.get(status.availability, fallback)


def _coverage_for_values(
    values: Sequence[object | None], *, status: SourceStatus | None, missing_reason: str,
) -> CoverageState:
    available = sum(value is not None for value in values)
    if not available:
        if status is not None and status.availability is not FactAvailability.AVAILABLE:
            return CoverageState("来源不可用", _status_reason(status, missing_reason))
        return CoverageState("未覆盖", missing_reason)
    if status is not None and status.availability is FactAvailability.STALE:
        return CoverageState("时效不足", _status_reason(status, "来源数据时效不足"))
    return CoverageState("可用" if available == len(values) else "部分可用", None if available == len(values) else missing_reason)


def _unavailable_status(status: SourceStatus | None) -> CoverageState | None:
    """Return a transparent status-only gap before interpreting saved values."""

    if status is None or status.availability is FactAvailability.AVAILABLE:
        return None
    if status.availability is FactAvailability.STALE:
        return CoverageState("时效不足", "来源数据时效不足")
    return CoverageState("来源不可用", _status_reason(status, "来源不可用"))


def _num(value: float | None) -> str:
    return f"{value:g}" if value is not None else "未覆盖"


def _finite(value: float | None) -> float | None:
    return value if value is not None and isfinite(value) else None


def _derived_source(ts_code: str, snapshot: FundamentalSnapshot) -> SourceReference:
    report = snapshot.reporting_period_end.strftime("%Y-%m-%d") if snapshot.reporting_period_end else "未覆盖"
    valuation = snapshot.valuation
    profitability = snapshot.profitability
    health = snapshot.financial_health
    coverage = snapshot.coverage
    def coverage_text(label: str, item: CoverageState) -> str:
        return f"{label}:{item.state}" + (f"({item.reason})" if item.reason else "")
    return SourceReference(
        source_id=f"derived-fundamental-{ts_code}-{snapshot.as_of:%Y%m%d%H%M%S}",
        source_type="financial",
        title=f"缓存基本面事实包 {ts_code} · {report}",
        published_at=snapshot.as_of,
        excerpt=(
            f"报告期={report}；P/E(TTM)={_num(valuation.pe_ttm)}；P/B={_num(valuation.pb)}；"
            f"PS(TTM)={_num(valuation.ps_ttm)}；PS(MRQ)={_num(valuation.ps_mrq)}；"
            f"同行PE分位={_num(valuation.industry_pe_percentile)}；"
            f"同行PB分位={_num(valuation.industry_pb_percentile)}；"
            f"营收同比={_num(profitability.revenue_yoy)}%；归母净利润同比={_num(profitability.net_profit_yoy)}%；"
            f"毛利率(%)={_num(profitability.gross_profit_margin)}；净利率(%)={_num(profitability.net_profit_margin)}；"
            f"流动比率={_num(health.current_ratio)}；速动比率={_num(health.quick_ratio)}；"
            f"现金比率={_num(health.cash_ratio)}；"
            f"ROE={_num(profitability.roe)}%；经营现金流={_num(health.operating_cashflow)}{health.operating_cashflow_unit or ''}；"
            f"资产负债率={_num(health.debt_to_asset)}%；行业={snapshot.industry_template.industry_name or '未覆盖'}；"
            f"覆盖状态={coverage_text('估值', coverage.valuation)}、"
            f"{coverage_text('盈利', coverage.profitability)}、"
            f"{coverage_text('财务健康', coverage.financial_health)}、"
            f"{coverage_text('行业模板', coverage.industry_template)}、"
            f"{coverage_text('报告期', coverage.reporting_period)}；"
            f"数据缺口={'；'.join(snapshot.data_gaps) or '无'}。"
        ),
    )


def _freeze_raw_sources(
    *, financial: FinancialSnapshot | None, valuation: ValuationSnapshot | None,
    industry: IndustryProfile | None, statuses: Sequence[SourceStatus],
    sources: Sequence[SourceReference],
) -> tuple[SourceReference, ...]:
    """Keep only exact cached references claimed by this fundamental packet."""

    referenced_ids = _dedupe((
        *((financial.source_id,) if financial else ()),
        *(valuation.source_ids if valuation else ()),
        *((industry.source_id,) if industry else ()),
        *(source_id for status in statuses if status.domain.value in {"financial", "valuation", "industry"} for source_id in status.source_ids),
    ))
    frozen_by_id: dict[str, SourceReference] = {}
    for source in sources:
        if source.source_id not in referenced_ids:
            continue
        if source.source_type != "financial":
            raise ValueError(f"基本面来源类型冲突：{source.source_id}")
        copy = source.model_copy(deep=True)
        existing = frozen_by_id.get(copy.source_id)
        if existing is not None and existing != copy:
            raise ValueError(f"基本面来源冲突：{copy.source_id}")
        frozen_by_id[copy.source_id] = copy
    return tuple(frozen_by_id[source_id] for source_id in referenced_ids if source_id in frozen_by_id)


def build_fundamental_research_evidence(
    *, ts_code: str, financial: FinancialSnapshot | None, valuation: ValuationSnapshot | None,
    industry: IndustryProfile | None, statuses: Sequence[SourceStatus],
    sources: Sequence[SourceReference], as_of: datetime, financial_max_age_days: int = 180,
) -> FundamentalResearchEvidence:
    """Freeze already-saved fundamental facts without fetching or scoring them."""

    own_statuses = tuple(status for status in statuses if status.ts_code == ts_code)
    financial_status = _availability(own_statuses, "financial", ts_code)
    # A small peer universe says nothing about a verified raw PB/PS observation.
    raw_statuses = [item for item in own_statuses
                    if "percentile" not in item.endpoint and "peer" not in item.endpoint]
    if valuation and valuation.source_verified and valuation.ts_code == ts_code:
        matching = [item for item in raw_statuses if set(item.source_ids).intersection(valuation.source_ids)]
        if matching:
            raw_statuses = matching
    valuation_status = _availability(raw_statuses, "valuation", ts_code)
    industry_status = _availability(own_statuses, "industry", ts_code)
    gaps: list[str] = []
    if valuation is not None and valuation.ts_code != ts_code:
        gaps.append("估值快照股票代码不匹配")
        valuation = None
    if industry is not None and industry.ts_code != ts_code:
        gaps.append("行业快照股票代码不匹配")
        industry = None
    if financial is None:
        gaps.append("财务快照未覆盖")
    if valuation is None:
        gaps.append("估值快照未覆盖")
    elif (valuation.industry_pe_percentile is None and valuation.industry_pb_percentile is None
          and any(item.error_code == "insufficient_verified_peers" for item in own_statuses)):
        gaps.append("同行分位有效样本不足，原始倍数不能替代同行分位")
    if industry is None:
        gaps.append("行业分类未覆盖")

    financial_raw_values = (
        financial.revenue_yoy if financial else None, financial.net_profit_yoy if financial else None,
        financial.roe if financial else None, financial.net_profit_margin if financial else None,
        financial.gross_profit_margin if financial else None, financial.operating_cashflow if financial else None,
        financial.debt_to_asset if financial else None, financial.current_ratio if financial else None,
        financial.quick_ratio if financial else None, financial.cash_ratio if financial else None,
    )
    valuation_raw_values = (
        valuation.pe_ttm if valuation else None, valuation.pe_dynamic if valuation else None,
        valuation.pe_static if valuation else None, valuation.pb if valuation else None,
        valuation.pb_mrq if valuation else None, valuation.ps_mrq if valuation else None,
        valuation.ps_ttm if valuation else None, valuation.industry_pe_percentile if valuation else None,
        valuation.industry_pb_percentile if valuation else None,
    )
    if any(value is not None and not isfinite(value) for value in financial_raw_values):
        gaps.append("财务指标含非有限数值")
    if any(value is not None and not isfinite(value) for value in valuation_raw_values):
        gaps.append("估值指标含非有限数值")
    profitability_values = tuple(_finite(value) for value in financial_raw_values[:5])
    health_values = (
        *(_finite(value) for value in financial_raw_values[5:]),
    )
    valuation_values = (
        *(_finite(value) for value in valuation_raw_values),
    )
    profitability_coverage = _coverage_for_values(profitability_values, status=financial_status, missing_reason="盈利指标不完整")
    health_coverage = _coverage_for_values(health_values, status=financial_status, missing_reason="财务健康指标不完整")
    valuation_coverage = _coverage_for_values(valuation_values, status=valuation_status, missing_reason="估值指标不完整")

    financial_status_gap = _unavailable_status(financial_status)
    valuation_status_gap = _unavailable_status(valuation_status)
    if financial_status_gap is not None:
        profitability_coverage = financial_status_gap
        health_coverage = financial_status_gap
    if valuation_status_gap is not None:
        valuation_coverage = valuation_status_gap

    if financial and not financial.source_verified:
        profitability_coverage = CoverageState("来源不可用", "财务来源不可验证")
        health_coverage = CoverageState("来源不可用", "财务来源不可验证")
        gaps.append("财务来源不可验证")
    if valuation and not valuation.source_verified:
        valuation_coverage = CoverageState("来源不可验证", "估值来源不可验证")
        gaps.append("估值来源不可验证")
    selected_available_statuses = tuple(
        status for status in (financial_status, valuation_status, industry_status)
        if status is not None and status.availability is FactAvailability.AVAILABLE
    )
    raw_sources = _freeze_raw_sources(
        financial=financial, valuation=valuation, industry=industry,
        statuses=selected_available_statuses, sources=sources,
    )
    resolved_source_ids = {source.source_id for source in raw_sources}
    def unresolved(label: str, source_ids: Sequence[str]) -> bool:
        missing = [source_id for source_id in source_ids if source_id not in resolved_source_ids]
        gaps.extend(f"数据来源快照缺失：{source_id}" for source_id in missing)
        return bool(missing)
    financial_required_ids = (
        *((financial.source_id,) if financial else ()),
        *(financial_status.source_ids if financial_status and financial_status.availability is FactAvailability.AVAILABLE else ()),
    )
    valuation_required_ids = (
        *(valuation.source_ids if valuation else ()),
        *(valuation_status.source_ids if valuation_status and valuation_status.availability is FactAvailability.AVAILABLE else ()),
    )
    industry_required_ids = (
        *((industry.source_id,) if industry else ()),
        *(industry_status.source_ids if industry_status and industry_status.availability is FactAvailability.AVAILABLE else ()),
    )
    financial_source_missing = financial is not None and unresolved("财务", financial_required_ids)
    if financial_source_missing:
        profitability_coverage = CoverageState("来源不可用", "财务来源快照缺失")
        health_coverage = CoverageState("来源不可用", "财务来源快照缺失")
    valuation_source_missing = valuation is not None and unresolved("估值", valuation_required_ids)
    if valuation_source_missing:
        valuation_coverage = CoverageState("来源不可用", "估值来源快照缺失")
    report_coverage: CoverageState
    if financial is None:
        report_coverage = CoverageState("未覆盖", "财务快照未覆盖")
    elif (as_of.date() - financial.report_period_end.date()).days > financial_max_age_days:
        report_coverage = CoverageState("时效不足", f"财报数据已超过{financial_max_age_days}天时效")
        gaps.append(report_coverage.reason or "财报数据时效不足")
    else:
        report_coverage = CoverageState("可用")
    if financial_source_missing:
        report_coverage = CoverageState("来源不可用", "财务来源快照缺失")

    if _unavailable_status(industry_status) is not None:
        status_gap = _unavailable_status(industry_status)
        assert status_gap is not None
        industry_coverage = CoverageState(status_gap.state, f"行业分类{status_gap.reason or status_gap.state}")
        gaps.append(industry_coverage.reason or "行业分类来源不可用")
    elif industry is None:
        industry_coverage = CoverageState("未覆盖", _status_reason(industry_status, "行业分类未覆盖"))
    elif industry.industry_kind is IndustryKind.NON_FINANCIAL and industry.source_verified:
        industry_coverage = CoverageState("可用")
    elif industry.industry_kind is IndustryKind.NON_FINANCIAL:
        industry_coverage = CoverageState("来源不可用", "行业分类来源不可验证")
        gaps.append("行业分类来源不可验证")
    elif industry.industry_kind is IndustryKind.FINANCIAL:
        industry_coverage = CoverageState("未覆盖", "金融行业基本面模板未覆盖")
        gaps.append("金融行业基本面模板未覆盖")
    else:
        industry_coverage = CoverageState("未覆盖", "行业分类未覆盖，无法应用基本面模板")
        gaps.append("行业分类未覆盖，无法应用基本面模板")

    industry_source_missing = (
        industry is not None and industry_coverage.state == "可用"
        and unresolved("行业", industry_required_ids)
    )
    if industry_source_missing:
        industry_coverage = CoverageState("来源不可用", "行业来源快照缺失")

    for item in (valuation_coverage, profitability_coverage, health_coverage, industry_coverage, report_coverage):
        if item.reason:
            gaps.append(item.reason)

    snapshot = FundamentalSnapshot(
        ts_code=ts_code, as_of=as_of,
        reporting_period_end=financial.report_period_end if financial else None,
        report_published_at=financial.published_at if financial else None,
        valuation=ValuationFacts(
            pe_ttm=_finite(valuation.pe_ttm) if valuation else None, pe_dynamic=_finite(valuation.pe_dynamic) if valuation else None,
            pe_static=_finite(valuation.pe_static) if valuation else None, pb=_finite(valuation.pb) if valuation else None,
            pb_mrq=_finite(valuation.pb_mrq) if valuation else None, ps_mrq=_finite(valuation.ps_mrq) if valuation else None,
            ps_ttm=_finite(valuation.ps_ttm) if valuation else None,
            industry_pe_percentile=_finite(valuation.industry_pe_percentile) if valuation else None,
            industry_pb_percentile=_finite(valuation.industry_pb_percentile) if valuation else None,
            as_of=valuation.as_of if valuation else None, source_ids=valuation.source_ids if valuation else (),
        ),
        profitability=ProfitabilityFacts(*profitability_values),
        financial_health=FinancialHealthFacts(
            operating_cashflow=_finite(financial.operating_cashflow) if financial else None,
            operating_cashflow_unit=financial.operating_cashflow_unit if financial else None,
            debt_to_asset=_finite(financial.debt_to_asset) if financial else None,
            current_ratio=_finite(financial.current_ratio) if financial else None,
            quick_ratio=_finite(financial.quick_ratio) if financial else None,
            cash_ratio=_finite(financial.cash_ratio) if financial else None,
        ),
        industry_template=IndustryTemplateFacts(
            industry_name=industry.industry_name if industry else None,
            industry_kind=industry.industry_kind.value if industry else None,
            updated_at=industry.updated_at if industry else None, source_id=industry.source_id if industry else None,
        ),
        coverage=FundamentalCoverageFacts(
            valuation=valuation_coverage, profitability=profitability_coverage,
            financial_health=health_coverage, industry_template=industry_coverage,
            reporting_period=report_coverage,
        ),
        data_gaps=_dedupe(gaps),
    )
    return FundamentalResearchEvidence(
        snapshot=snapshot, source=_derived_source(ts_code, snapshot),
        raw_sources=raw_sources,
        data_gaps=snapshot.data_gaps,
    )
