"""Auditable, deterministic 20-trading-day attention scoring.

This module intentionally contains no LLM calls.  It distinguishes an absent
or stale field from a weak field, so missing data can never become a positive
investment signal by accident.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from statistics import fmean

from pydantic import BaseModel, ConfigDict, Field, model_validator

from finscope.data.models import DailyBar


class ResearchStyle(StrEnum):
    BALANCED = "balanced"
    VALUE = "value"


class IndustryKind(StrEnum):
    NON_FINANCIAL = "non_financial"
    FINANCIAL = "financial"
    UNKNOWN = "unknown"


class AttentionRating(StrEnum):
    STRONG = "strong_attention"
    MODERATE = "moderate_attention"
    WATCH = "watch"
    AVOID = "cautious_avoid"


class FactorStatus(StrEnum):
    AVAILABLE = "available"
    MISSING = "missing"
    STALE = "stale"
    NOT_COVERED = "not_covered"
    INVALID = "invalid"


RATING_LABELS = {
    AttentionRating.STRONG: "强烈关注",
    AttentionRating.MODERATE: "适度关注",
    AttentionRating.WATCH: "观望",
    AttentionRating.AVOID: "谨慎规避",
}


class ScorePolicy(BaseModel):
    """Versioned score policy; persisted with every later analysis run."""

    model_config = ConfigDict(frozen=True)

    version: str = "attention-v2"
    financial_max_age_days: int = Field(default=180, ge=30, le=366)
    market_max_age_days: int = Field(default=10, ge=1, le=30)
    deep_research_threshold: float = Field(default=60, ge=0, le=100)
    valuation_max_age_days: int = Field(default=10, ge=1, le=60)
    event_max_age_days: int = Field(default=30, ge=1, le=180)
    risk_penalty_max: float = Field(default=25, ge=0, le=25)


class FinancialSnapshot(BaseModel):
    """Latest verified non-financial report values used in the strict template."""

    model_config = ConfigDict(frozen=True)

    report_period_end: datetime
    published_at: datetime
    source_id: str = Field(min_length=1)
    revenue_yoy: float | None = None
    net_profit_yoy: float | None = None
    roe: float | None = None
    operating_cashflow: float | None = None
    operating_cashflow_unit: str = "unknown"
    debt_to_asset: float | None = None
    net_profit_margin: float | None = None
    gross_profit_margin: float | None = None
    current_ratio: float | None = None
    quick_ratio: float | None = None
    cash_ratio: float | None = None
    source_verified: bool = True

    def missing_required_fields(self, *, as_of: datetime, policy: ScorePolicy) -> list[str]:
        missing = [
            label
            for key, label in (
                ("revenue_yoy", "营收同比"),
                ("net_profit_yoy", "归母净利润同比"),
                ("roe", "ROE"),
                ("operating_cashflow", "经营现金流"),
                ("debt_to_asset", "资产负债率"),
            )
            if getattr(self, key) is None
        ]
        if not self.source_verified:
            missing.append("基本面来源不可验证")
        age_days = (as_of.date() - self.report_period_end.date()).days
        if age_days > policy.financial_max_age_days:
            missing.append(f"财报已超过{policy.financial_max_age_days}天时效")
        return missing


class IndustryProfile(BaseModel):
    """Verified industry classification used to select a score template."""

    model_config = ConfigDict(frozen=True)

    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH|BJ)$")
    industry_name: str = Field(min_length=1)
    industry_kind: IndustryKind
    source_id: str = Field(min_length=1)
    updated_at: datetime
    source_verified: bool = True


class HardRiskFlag(BaseModel):
    """A risk may only be active when its source has been verified."""

    model_config = ConfigDict(frozen=True)

    code: str = Field(min_length=1)
    label: str = Field(min_length=1)
    source_id: str = Field(min_length=1)
    verified: bool = True
    severe: bool = True


class ResearchScorecard(BaseModel):
    """The immutable deterministic boundary supplied to all research Agents."""

    model_config = ConfigDict(frozen=True)

    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH|BJ)$")
    as_of: datetime
    style: ResearchStyle
    industry_kind: IndustryKind
    score: float = Field(ge=0, le=100)
    rating: AttentionRating
    coverage_rate: float = Field(ge=0, le=1)
    factor_scores: dict[str, float | None]
    factor_statuses: dict[str, FactorStatus] = Field(default_factory=dict)
    factor_details: dict[str, dict[str, float | str | tuple[str, ...] | None]] = Field(default_factory=dict)
    base_score: float = Field(default=0, ge=0, le=100)
    risk_penalty: float = Field(default=0, ge=0, le=25)
    risk_penalty_source_ids: tuple[str, ...] = ()
    hard_risk_triggered: bool
    hard_risk_flags: tuple[HardRiskFlag, ...] = ()
    data_gaps: tuple[str, ...] = ()
    risk_not_covered: tuple[str, ...] = ()
    source_ids: tuple[str, ...] = ()
    policy_version: str
    deep_research_eligible: bool

    @model_validator(mode="after")
    def hard_risk_must_avoid(self) -> "ResearchScorecard":
        if self.hard_risk_triggered and self.rating is not AttentionRating.AVOID:
            raise ValueError("a hard risk must result in cautious_avoid")
        return self


def _clamp(value: float) -> float:
    return round(min(100.0, max(0.0, value)), 2)


def _threshold_score(value: float, thresholds: tuple[tuple[float, float], ...]) -> float:
    for threshold, score in thresholds:
        if value >= threshold:
            return score
    return 15.0


def _fundamental_score(snapshot: FinancialSnapshot) -> float:
    """Score a complete non-financial report; no missing value reaches here."""

    assert snapshot.revenue_yoy is not None
    assert snapshot.net_profit_yoy is not None
    assert snapshot.roe is not None
    assert snapshot.operating_cashflow is not None
    assert snapshot.debt_to_asset is not None
    values = (
        _threshold_score(snapshot.revenue_yoy, ((20, 100), (10, 75), (0, 50))),
        _threshold_score(snapshot.net_profit_yoy, ((20, 100), (10, 75), (0, 50))),
        _threshold_score(snapshot.roe, ((15, 100), (10, 75), (5, 55))),
        80.0 if snapshot.operating_cashflow > 0 else 20.0,
        _threshold_score(100 - snapshot.debt_to_asset, ((60, 100), (40, 75), (20, 50))),
    )
    return _clamp(fmean(values))


def _technical_score(bars: list[DailyBar], *, as_of: datetime, policy: ScorePolicy) -> tuple[float | None, list[str], list[str]]:
    """Calculate a transparent trend/volume score from a 60-day price window."""

    if not bars:
        return None, ["缺少日线行情"], []
    ordered = sorted(bars, key=lambda item: item.traded_at)
    age_days = (as_of.date() - ordered[-1].traded_at.date()).days
    if age_days > policy.market_max_age_days:
        return None, [f"日线数据已超过{policy.market_max_age_days}天时效"], [ordered[-1].source_id]
    if len(ordered) < 60:
        return None, ["日线不足60个交易日，无法计算趋势评分"], [item.source_id for item in ordered]
    closes = [item.close for item in ordered]
    volumes = [item.volume for item in ordered]
    latest = ordered[-1]
    ma20 = fmean(closes[-20:])
    ma60 = fmean(closes[-60:])
    return20 = (latest.close / closes[-20] - 1) * 100 if closes[-20] else 0.0
    avg_volume = fmean(volumes[-6:-1])
    volume_ratio = latest.volume / avg_volume if avg_volume else 0.0
    trend = 50 + (12 if latest.close >= ma20 else -12) + (12 if ma20 >= ma60 else -12)
    momentum = _clamp(50 + min(20, max(-20, return20)))
    volume = _clamp(45 + min(25, max(-15, (volume_ratio - 1) * 25)))
    return _clamp(0.5 * trend + 0.3 * momentum + 0.2 * volume), [], [item.source_id for item in ordered]


def _rating_from_score(score: float) -> AttentionRating:
    if score >= 80:
        return AttentionRating.STRONG
    if score >= 60:
        return AttentionRating.MODERATE
    if score >= 40:
        return AttentionRating.WATCH
    return AttentionRating.AVOID


def _cap_rating(rating: AttentionRating, maximum: AttentionRating) -> AttentionRating:
    order = {
        AttentionRating.AVOID: 0,
        AttentionRating.WATCH: 1,
        AttentionRating.MODERATE: 2,
        AttentionRating.STRONG: 3,
    }
    return rating if order[rating] <= order[maximum] else maximum


def build_scorecard(
    *,
    ts_code: str,
    as_of: datetime,
    industry_kind: IndustryKind,
    bars: list[DailyBar],
    financial_snapshot: FinancialSnapshot | None = None,
    valuation_score: float | None = None,
    event_score: float | None = None,
    hard_risks: list[HardRiskFlag] | None = None,
    style: ResearchStyle = ResearchStyle.BALANCED,
    policy: ScorePolicy | None = None,
    additional_source_ids: list[str] | tuple[str, ...] = (),
    additional_data_gaps: list[str] | tuple[str, ...] = (),
    uncovered_risks: list[str] | tuple[str, ...] | None = None,
    valuation_snapshot: object | None = None,
    verified_events: list[object] | tuple[object, ...] = (),
    verified_risk_penalties: Sequence[object] = (),
    risk_penalty: float = 0,
) -> ResearchScorecard:
    """Build a scorecard without silently filling missing facts.

    Financial industries are deliberately capped until a separately validated
    template exists.  Uncovered risks are disclosed rather than interpreted as
    absent risks.
    """

    policy = policy or ScorePolicy()
    gaps: list[str] = []
    risk_not_covered = list(uncovered_risks) if uncovered_risks is not None else ["质押", "减持", "立案调查", "解禁"]
    technical_score, technical_gaps, market_sources = _technical_score(bars, as_of=as_of, policy=policy)
    gaps.extend(technical_gaps)
    gaps.extend(additional_data_gaps)
    fundamental_score: float | None = None
    fundamental_status = FactorStatus.MISSING
    financial_sources: list[str] = []
    if industry_kind is IndustryKind.NON_FINANCIAL:
        if financial_snapshot is None:
            gaps.append("缺少非金融行业基本面快照")
        else:
            missing = financial_snapshot.missing_required_fields(as_of=as_of, policy=policy)
            financial_sources.append(financial_snapshot.source_id)
            if missing:
                gaps.extend(missing)
                fundamental_status = FactorStatus.STALE if any("超过" in item for item in missing) else FactorStatus.MISSING
            else:
                fundamental_score = _fundamental_score(financial_snapshot)
                fundamental_status = FactorStatus.AVAILABLE
    elif industry_kind is IndustryKind.FINANCIAL:
        gaps.append("金融行业基本面模板未覆盖")
        fundamental_status = FactorStatus.NOT_COVERED
    else:
        gaps.append("行业分类未覆盖，无法应用基本面模板")
        fundamental_status = FactorStatus.NOT_COVERED

    weights = (
        {"fundamental": 35, "valuation": 20, "technical": 20, "event": 25}
        if style is ResearchStyle.BALANCED
        else {"fundamental": 45, "valuation": 30, "technical": 10, "event": 15}
    )
    valuation_value: float | None = None
    valuation_status = FactorStatus.NOT_COVERED
    valuation_sources: tuple[str, ...] = ()
    if valuation_score is not None:
        gaps.append("已忽略未审计的估值裸分数")
    if valuation_snapshot is not None:
        valuation_time = getattr(valuation_snapshot, "as_of", None)
        percentiles = (
            (getattr(valuation_snapshot, "industry_pe_percentile", None), getattr(valuation_snapshot, "pe_peer_count", None)),
            (getattr(valuation_snapshot, "industry_pb_percentile", None), getattr(valuation_snapshot, "pb_peer_count", None)),
        )
        valid = [float(percentile) for percentile, count in percentiles if percentile is not None and isinstance(count, int) and count >= 10]
        sources = getattr(valuation_snapshot, "source_ids", ())
        source_verified = getattr(valuation_snapshot, "source_verified", False) is True
        peer_evidence_source_id = getattr(valuation_snapshot, "peer_evidence_source_id", None)
        peer_contract_valid = (
            (getattr(valuation_snapshot, "valuation_method", None), getattr(valuation_snapshot, "valuation_method_version", None))
            in {
                ("tushare_daily_basic_exact_industry", "v1"),
                ("eastmoney_clist_exact_industry", "v1"),
                ("sina_hq_node_exact_industry", "v1"),
            }
            and peer_evidence_source_id in sources
        )
        if source_verified and peer_contract_valid and valuation_time and valid and sources and 0 <= (as_of.date() - valuation_time.date()).days <= policy.valuation_max_age_days:
            valuation_value = _clamp(100 * (1 - fmean(valid)))
            valuation_status = FactorStatus.AVAILABLE
            valuation_sources = tuple(str(item) for item in sources)
        else:
            valuation_value = None
            valuation_status = FactorStatus.NOT_COVERED
            gaps.append(
                "估值来源不可验证"
                if not source_verified
                else "估值缺少可验证的同行分位证据"
            )
    event_value: float | None = None
    event_status = FactorStatus.NOT_COVERED
    if event_score is not None:
        gaps.append("已忽略未审计的事件裸分数")
    eligible_events: list[object] = []
    event_candidates_without_contract = False
    official_announcement_kinds = {
        "official_announcement", "company_announcement", "performance_forecast",
    }
    for item in verified_events:
        occurred_at = getattr(item, "occurred_at", None)
        if (
            getattr(item, "verified", False) is not True
            or getattr(item, "ts_code", None) != ts_code
            or str(getattr(item, "kind", "")).lower() not in official_announcement_kinds
            or not isinstance(occurred_at, datetime)
            or not getattr(item, "source_id", "")
        ):
            continue
        event_age_days = (as_of.date() - occurred_at.date()).days
        if not 0 <= event_age_days <= policy.event_max_age_days:
            continue
        deterministic_impact = getattr(item, "deterministic_impact", None)
        impact_rule_version = getattr(item, "impact_rule_version", None)
        if (
            deterministic_impact not in {"positive", "negative", "neutral"}
            or not isinstance(impact_rule_version, str)
            or not impact_rule_version.strip()
        ):
            event_candidates_without_contract = True
            continue
        eligible_events.append(item)
    impacts = [str(getattr(item, "deterministic_impact", "")).lower() for item in eligible_events]
    event_sources = tuple(dict.fromkeys(str(getattr(item, "source_id")) for item in eligible_events))
    if impacts:
        event_value = _clamp(50 + 15 * impacts.count("positive") - 15 * impacts.count("negative"))
        event_status = FactorStatus.AVAILABLE
    elif event_candidates_without_contract:
        gaps.append("事件缺少确定性影响及规则版本，不计入事件评分")
    elif verified_events:
        gaps.append("没有时效内且可验证的官方公告，事件因子未覆盖")
    else:
        gaps.append("事件数据未覆盖或无可验证公告，事件因子未覆盖")
    factor_scores = {
        "fundamental": fundamental_score,
        "valuation": _clamp(valuation_value) if valuation_value is not None else None,
        "technical": technical_score,
        "event": _clamp(event_value) if event_value is not None else None,
    }
    technical_status = FactorStatus.AVAILABLE if technical_score is not None else (FactorStatus.STALE if any("时效" in item for item in technical_gaps) else FactorStatus.MISSING)
    factor_statuses = {"fundamental": fundamental_status, "valuation": valuation_status, "technical": technical_status, "event": event_status}
    coverage_rate = sum(weights[name] for name, value in factor_scores.items() if value is not None) / 100
    available_weight = sum(weights[name] for name, value in factor_scores.items() if value is not None)
    base_score = sum(weights[name] * value for name, value in factor_scores.items() if value is not None) / available_weight if available_weight else 0
    risks = tuple(item for item in (hard_risks or []) if item.verified and item.severe)
    # Import lazily to avoid the facts -> scoring import used by HardRiskFlag.
    # Auditless legacy numeric penalties are intentionally ignored: callers
    # must provide the immutable fact contract below to affect a score.
    from .facts import VerifiedRiskPenalty

    hard_risk_codes = {item.code for item in risks}
    hard_risk_sources = {item.source_id for item in risks}
    accepted_penalties: list[VerifiedRiskPenalty] = []
    seen_penalty_keys: set[tuple[str, str]] = set()
    for item in verified_risk_penalties:
        if not isinstance(item, VerifiedRiskPenalty):
            continue
        if item.code in hard_risk_codes or item.source_id in hard_risk_sources:
            continue
        identity = (item.code, item.source_id)
        if identity in seen_penalty_keys:
            continue
        seen_penalty_keys.add(identity)
        accepted_penalties.append(item)
    applied_penalty = min(
        sum(item.points for item in accepted_penalties), policy.risk_penalty_max
    )
    penalty_sources = tuple(dict.fromkeys(item.source_id for item in accepted_penalties))
    score = _clamp(base_score - applied_penalty)
    if risks:
        rating = AttentionRating.AVOID
    else:
        rating = _rating_from_score(score)
        if fundamental_score is None:
            rating = _cap_rating(rating, AttentionRating.WATCH)
        if coverage_rate < 0.60:
            rating = _cap_rating(rating, AttentionRating.WATCH)
        elif coverage_rate < 0.80:
            rating = _cap_rating(rating, AttentionRating.MODERATE)
    sources = tuple(
        dict.fromkeys(
            [
                *market_sources,
                *financial_sources,
                *additional_source_ids,
                *valuation_sources,
                *event_sources,
                *(item.source_id for item in risks),
                *penalty_sources,
            ]
        )
    )
    factor_source_ids = {
        "fundamental": tuple(financial_sources) if fundamental_score is not None else (),
        "valuation": valuation_sources if factor_scores["valuation"] is not None else (),
        "technical": tuple(market_sources) if technical_score is not None else (),
        "event": event_sources if factor_scores["event"] is not None else (),
    }
    factor_details = {
        name: {
            "score": factor_scores[name],
            "weight": float(weights[name]),
            "status": factor_statuses[name].value,
            "contribution": round(weights[name] * factor_scores[name] / available_weight, 2)
            if factor_scores[name] is not None and available_weight
            else None,
            "source_ids": factor_source_ids[name],
        }
        for name in weights
    }
    return ResearchScorecard(
        ts_code=ts_code, as_of=as_of, style=style, industry_kind=industry_kind,
        score=score, rating=rating, coverage_rate=coverage_rate,
        factor_scores=factor_scores, hard_risk_triggered=bool(risks),
        factor_statuses=factor_statuses,
        factor_details=factor_details,
        base_score=_clamp(base_score),
        risk_penalty=applied_penalty,
        risk_penalty_source_ids=penalty_sources,
        hard_risk_flags=risks, data_gaps=tuple(dict.fromkeys(gaps)),
        risk_not_covered=tuple(risk_not_covered), source_ids=sources,
        policy_version=policy.version,
        deep_research_eligible=(not risks and score >= policy.deep_research_threshold and rating in {AttentionRating.STRONG, AttentionRating.MODERATE}),
    )
