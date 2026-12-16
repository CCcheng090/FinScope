"""Auditable, deterministic 20-trading-day attention scoring.

This module intentionally contains no LLM calls.  It distinguishes an absent
or stale field from a weak field, so missing data can never become a positive
investment signal by accident.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from enum import StrEnum
from statistics import fmean

from pydantic import BaseModel, ConfigDict, Field, model_validator

from finscope.data.models import DailyBar
from finscope.research.technical_ratings import (
    MIN_TECHNICAL_BARS,
    TechnicalRatingResult,
    evaluate_technical_ratings,
)


class ResearchStyle(StrEnum):
    BALANCED = "balanced"
    MOMENTUM = "momentum"
    VALUE = "value"


NEUTRAL_ANCHOR = 50.0
EVENT_DELTA_LIMIT = 15.0

# Modular, pluggable core factor weights per research style (sum to 100).
# Sparse official announcements act as a bounded impulse modifier (event_delta in [-15, +15])
# rather than diluting coverage or dominating the denominator when no news occurs.
STRATEGY_WEIGHTS: dict[ResearchStyle, dict[str, int]] = {
    ResearchStyle.BALANCED: {"technical": 50, "fundamental": 30, "valuation": 20},
    ResearchStyle.MOMENTUM: {"technical": 75, "fundamental": 15, "valuation": 10},
    ResearchStyle.VALUE: {"technical": 25, "fundamental": 45, "valuation": 30},
}


class IndustryKind(StrEnum):
    NON_FINANCIAL = "non_financial"
    FINANCIAL = "financial"
    UNKNOWN = "unknown"


class AttentionRating(StrEnum):
    # v3 5-tier directional ratings (aligned with TradingView -0.5/-0.1/+0.1/+0.5 -> 25/45/55/75)
    STRONG_BULL = "strong_bull"
    BULL = "bull"
    NEUTRAL = "neutral"
    BEAR = "bear"
    STRONG_BEAR = "strong_bear"
    # Legacy v2 values retained so frozen historical archives remain deserializable with identical hashes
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
    AttentionRating.STRONG_BULL: "强烈看多",
    AttentionRating.BULL: "看多",
    AttentionRating.NEUTRAL: "中立",
    AttentionRating.BEAR: "看空",
    AttentionRating.STRONG_BEAR: "强烈看空",
    AttentionRating.STRONG: "强烈关注",
    AttentionRating.MODERATE: "适度关注",
    AttentionRating.WATCH: "观望",
    AttentionRating.AVOID: "谨慎规避",
}


class ScorePolicy(BaseModel):
    """Versioned score policy; persisted with every later analysis run."""

    model_config = ConfigDict(frozen=True)

    version: str = "attention-v3"
    financial_max_age_days: int = Field(default=180, ge=30, le=366)
    market_max_age_days: int = Field(default=10, ge=1, le=30)
    deep_research_threshold: float = Field(default=55, ge=0, le=100)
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
    factor_details: dict[str, dict[str, float | int | bool | str | tuple[str, ...] | None]] = Field(default_factory=dict)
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
        if self.hard_risk_triggered and self.rating not in {AttentionRating.STRONG_BEAR, AttentionRating.AVOID}:
            raise ValueError("a hard risk must result in strong_bear or cautious_avoid")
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


def _technical_score(
    bars: list[DailyBar],
    *,
    as_of: datetime,
    policy: ScorePolicy,
) -> tuple[TechnicalRatingResult | None, list[str], list[str]]:
    """Calculate deterministic TradingView 26-indicator technical ratings."""

    if not bars:
        return None, ["缺少日线行情"], []
    ordered = sorted(bars, key=lambda item: item.traded_at)
    age_days = (as_of.date() - ordered[-1].traded_at.date()).days
    if age_days > policy.market_max_age_days:
        return None, [f"日线数据已超过{policy.market_max_age_days}天时效"], [ordered[-1].source_id]
    if len(ordered) < MIN_TECHNICAL_BARS:
        return None, [f"日线不足{MIN_TECHNICAL_BARS}个交易日，无法计算技术评级"], [item.source_id for item in ordered]
    result = evaluate_technical_ratings(ordered)
    if result is None:
        return None, [f"日线不足{MIN_TECHNICAL_BARS}个交易日，无法计算技术评级"], [item.source_id for item in ordered]
    return result, [], [item.source_id for item in ordered]


def _rating_from_score(
    score: float,
    *,
    strong_bull: float = 75.0,
    bull: float = 55.0,
    neutral: float = 45.0,
    bear: float = 25.0,
) -> AttentionRating:
    if score >= strong_bull:
        return AttentionRating.STRONG_BULL
    if score >= bull:
        return AttentionRating.BULL
    if score >= neutral:
        return AttentionRating.NEUTRAL
    if score >= bear:
        return AttentionRating.BEAR
    return AttentionRating.STRONG_BEAR


def compute_score_with_spec(
    *,
    spec: Any,
    technical_score: float | None,
    fundamental_score: float | None,
    valuation_score: float | None,
    extra_factor_scores: Mapping[str, float | None] | None = None,
    event_delta: float = 0.0,
    risk_penalty: float = 0.0,
    hard_risk_triggered: bool = False,
) -> tuple[float, float, float, AttentionRating, bool]:
    """Evaluate combined score & 5-tier rating using a versioned ScoringStrategySpec."""

    weights = spec.weight_map()
    core: dict[str, float | None] = {
        "technical": technical_score,
        "fundamental": fundamental_score,
        "valuation": valuation_score,
    }
    if extra_factor_scores:
        for name, value in extra_factor_scores.items():
            if name in weights and name not in core:
                core[name] = value
    for name in weights:
        core.setdefault(name, None)
    available_weight = sum(weights[name] for name, value in core.items() if value is not None)
    coverage_rate = round(available_weight / 100.0, 4)

    max_delta = float(spec.event_modifier.max_abs_delta)
    clamped_delta = max(-max_delta, min(max_delta, float(event_delta)))
    anchor = float(spec.neutral_anchor)
    if available_weight == 0:
        base_score = 0.0
    else:
        weighted = (
            sum(
                weights[name] * (float(value) if value is not None else anchor)
                for name, value in core.items()
            )
            / 100.0
        )
        base_score = _clamp(weighted + clamped_delta)

    capped_penalty = min(max(0.0, float(risk_penalty)), float(spec.risk_penalty_max))
    score = _clamp(base_score - capped_penalty)

    thresholds = spec.rating_thresholds
    caps = spec.coverage_caps
    if hard_risk_triggered:
        rating = AttentionRating.STRONG_BEAR
    elif available_weight == 0:
        rating = AttentionRating.NEUTRAL
    else:
        rating = _rating_from_score(
            score,
            strong_bull=thresholds.strong_bull,
            bull=thresholds.bull,
            neutral=thresholds.neutral,
            bear=thresholds.bear,
        )
        if caps.require_technical_for_above_neutral and technical_score is None:
            rating = _cap_rating(rating, AttentionRating.NEUTRAL)
        if coverage_rate < caps.min_for_above_neutral:
            rating = _cap_rating(rating, AttentionRating.NEUTRAL)
        elif coverage_rate < caps.min_for_strong_bull:
            rating = _cap_rating(rating, AttentionRating.BULL)

    deep_research_eligible = (
        not hard_risk_triggered
        and score >= float(spec.deep_research_threshold)
        and rating in {AttentionRating.STRONG_BULL, AttentionRating.BULL}
    )
    return base_score, score, coverage_rate, rating, deep_research_eligible


def _cap_rating(rating: AttentionRating, maximum: AttentionRating) -> AttentionRating:
    order = {
        AttentionRating.STRONG_BEAR: 0,
        AttentionRating.BEAR: 1,
        AttentionRating.NEUTRAL: 2,
        AttentionRating.BULL: 3,
        AttentionRating.STRONG_BULL: 4,
        # Legacy ordering fallback
        AttentionRating.AVOID: 0,
        AttentionRating.WATCH: 2,
        AttentionRating.MODERATE: 3,
        AttentionRating.STRONG: 4,
    }
    return rating if order[rating] <= order[maximum] else maximum


def compute_strategy_score(
    *,
    style: ResearchStyle,
    technical_score: float | None,
    fundamental_score: float | None,
    valuation_score: float | None,
    event_delta: float = 0.0,
    risk_penalty: float = 0.0,
    hard_risk_triggered: bool = False,
    deep_research_threshold: float = 55.0,
) -> tuple[float, float, float, AttentionRating, bool]:
    """Single source of truth for combining sub-scores under any ResearchStyle.

    Returns ``(base_score, score, coverage_rate, rating, deep_research_eligible)``.
    Missing core factors shrink toward ``NEUTRAL_ANCHOR`` (50.0) instead of dropping
    out of the denominator, preventing low-coverage sub-new stocks from topping rankings.
    """

    weights = STRATEGY_WEIGHTS[style]
    core = {
        "technical": technical_score,
        "fundamental": fundamental_score,
        "valuation": valuation_score,
    }
    available_weight = sum(weights[name] for name, value in core.items() if value is not None)
    coverage_rate = round(available_weight / 100.0, 4)

    clamped_delta = max(-EVENT_DELTA_LIMIT, min(EVENT_DELTA_LIMIT, float(event_delta)))
    if available_weight == 0:
        base_score = 0.0
    else:
        weighted = (
            sum(
                weights[name] * (float(value) if value is not None else NEUTRAL_ANCHOR)
                for name, value in core.items()
            )
            / 100.0
        )
        base_score = _clamp(weighted + clamped_delta)

    score = _clamp(base_score - max(0.0, float(risk_penalty)))

    if hard_risk_triggered:
        rating = AttentionRating.STRONG_BEAR
    elif available_weight == 0:
        rating = AttentionRating.NEUTRAL
    else:
        rating = _rating_from_score(score)
        if technical_score is None:
            rating = _cap_rating(rating, AttentionRating.NEUTRAL)
        if coverage_rate < 0.50:
            rating = _cap_rating(rating, AttentionRating.NEUTRAL)
        elif coverage_rate < 0.75:
            rating = _cap_rating(rating, AttentionRating.BULL)

    deep_research_eligible = (
        not hard_risk_triggered
        and score >= deep_research_threshold
        and rating in {AttentionRating.STRONG_BULL, AttentionRating.BULL}
    )
    return base_score, score, coverage_rate, rating, deep_research_eligible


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
    strategy: object | None = None,
) -> ResearchScorecard:
    """Build a scorecard without silently filling missing facts.

    Financial industries are deliberately capped until a separately validated
    template exists.  Uncovered risks are disclosed rather than interpreted as
    absent risks.  When ``strategy`` (a ``ScoringStrategySpec``) is provided,
    factor calculation and aggregation run through the pluggable FactorRegistry.
    """

    if strategy is not None:
        return _build_scorecard_with_strategy(
            strategy=strategy,
            ts_code=ts_code,
            as_of=as_of,
            industry_kind=industry_kind,
            bars=bars,
            financial_snapshot=financial_snapshot,
            valuation_score=valuation_score,
            event_score=event_score,
            hard_risks=hard_risks,
            additional_source_ids=additional_source_ids,
            additional_data_gaps=additional_data_gaps,
            uncovered_risks=uncovered_risks,
            valuation_snapshot=valuation_snapshot,
            verified_events=verified_events,
            verified_risk_penalties=verified_risk_penalties,
        )

    policy = policy or ScorePolicy()
    gaps: list[str] = []
    risk_not_covered = list(uncovered_risks) if uncovered_risks is not None else ["质押", "减持", "立案调查", "解禁"]
    tech_result, technical_gaps, market_sources = _technical_score(bars, as_of=as_of, policy=policy)
    technical_score: float | None = tech_result.score if tech_result is not None else None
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

    weights = STRATEGY_WEIGHTS[style]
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
                ("tencent_qt_exact_industry", "v1"),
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
    event_delta: float = 0.0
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
        raw_delta = 8.0 * impacts.count("positive") - 8.0 * impacts.count("negative")
        event_delta = round(max(-EVENT_DELTA_LIMIT, min(EVENT_DELTA_LIMIT, raw_delta)), 2)
        event_value = _clamp(NEUTRAL_ANCHOR + event_delta)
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
    technical_status = (
        FactorStatus.AVAILABLE
        if technical_score is not None
        else (FactorStatus.STALE if any("时效" in item for item in technical_gaps) else FactorStatus.MISSING)
    )
    factor_statuses = {
        "fundamental": fundamental_status,
        "valuation": valuation_status,
        "technical": technical_status,
        "event": event_status,
    }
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

    base_score, score, coverage_rate, rating, deep_research_eligible = compute_strategy_score(
        style=style,
        technical_score=factor_scores["technical"],
        fundamental_score=factor_scores["fundamental"],
        valuation_score=factor_scores["valuation"],
        event_delta=event_delta,
        risk_penalty=applied_penalty,
        hard_risk_triggered=bool(risks),
        deep_research_threshold=policy.deep_research_threshold,
    )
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
    factor_details: dict[str, dict[str, float | int | str | tuple[str, ...] | None]] = {}
    for name in ("fundamental", "valuation", "technical"):
        val = factor_scores[name]
        entry: dict[str, float | int | str | tuple[str, ...] | None] = {
            "score": val,
            "weight": float(weights[name]),
            "status": factor_statuses[name].value,
            "contribution": round(weights[name] * val / 100.0, 2) if val is not None else None,
            "source_ids": factor_source_ids[name],
        }
        if name == "technical" and tech_result is not None:
            entry.update(tech_result.as_compact_dict())
        factor_details[name] = entry
    factor_details["event"] = {
        "score": factor_scores["event"],
        "weight": 0.0,
        "delta": event_delta if factor_scores["event"] is not None else None,
        "status": factor_statuses["event"].value,
        "contribution": event_delta if factor_scores["event"] is not None else None,
        "source_ids": factor_source_ids["event"],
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
        deep_research_eligible=deep_research_eligible,
    )


def _build_scorecard_with_strategy(
    *,
    strategy: Any,
    ts_code: str,
    as_of: datetime,
    industry_kind: IndustryKind,
    bars: list[DailyBar],
    financial_snapshot: FinancialSnapshot | None,
    valuation_score: float | None,
    event_score: float | None,
    hard_risks: list[HardRiskFlag] | None,
    additional_source_ids: list[str] | tuple[str, ...],
    additional_data_gaps: list[str] | tuple[str, ...],
    uncovered_risks: list[str] | tuple[str, ...] | None,
    valuation_snapshot: object | None,
    verified_events: list[object] | tuple[object, ...],
    verified_risk_penalties: Sequence[object],
) -> ResearchScorecard:
    from finscope.research.factors import DEFAULT_FACTOR_REGISTRY, FactorContext
    from .facts import VerifiedRiskPenalty

    gaps: list[str] = []
    risk_not_covered = list(uncovered_risks) if uncovered_risks is not None else ["质押", "减持", "立案调查", "解禁"]
    if valuation_score is not None:
        gaps.append("已忽略未审计的估值裸分数")
    if event_score is not None:
        gaps.append("已忽略未审计的事件裸分数")

    outputs = {}
    for slot in strategy.factors:
        calc = DEFAULT_FACTOR_REGISTRY.get(slot.calculator_id)
        ctx = FactorContext(
            ts_code=ts_code,
            as_of=as_of,
            industry_kind=industry_kind,
            bars=bars,
            financial_snapshot=financial_snapshot,
            valuation_snapshot=valuation_snapshot,
            verified_events=verified_events,
            max_age_days=slot.max_age_days,
            params=dict(slot.params),
        )
        out = calc(ctx)
        outputs[slot.factor_name] = out
        gaps.extend(out.gaps)

    gaps.extend(additional_data_gaps)

    event_spec = strategy.event_modifier
    event_calc = DEFAULT_FACTOR_REGISTRY.get(event_spec.calculator_id)
    event_out = event_calc(
        FactorContext(
            ts_code=ts_code,
            as_of=as_of,
            industry_kind=industry_kind,
            bars=bars,
            financial_snapshot=financial_snapshot,
            valuation_snapshot=valuation_snapshot,
            verified_events=verified_events,
            max_age_days=event_spec.max_age_days,
            params={
                "step_delta": event_spec.step_delta,
                "max_abs_delta": event_spec.max_abs_delta,
                "neutral_anchor": strategy.neutral_anchor,
            },
        )
    )
    gaps.extend(event_out.gaps)

    risks = tuple(item for item in (hard_risks or []) if item.verified and item.severe)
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
        sum(item.points for item in accepted_penalties), float(strategy.risk_penalty_max),
    )
    penalty_sources = tuple(dict.fromkeys(item.source_id for item in accepted_penalties))

    core_names = [slot.factor_name for slot in strategy.factors]
    ordered_names = [
        *(name for name in ("fundamental", "valuation", "technical") if name in outputs),
        *(name for name in core_names if name not in {"fundamental", "valuation", "technical"}),
    ]
    factor_scores = {
        **{name: outputs[name].score for name in ordered_names},
        "event": event_out.score,
    }
    factor_statuses = {
        **{name: FactorStatus(outputs[name].status) for name in ordered_names},
        "event": FactorStatus(event_out.status),
    }
    extra_scores = {
        name: outputs[name].score
        for name in ordered_names
        if name not in {"fundamental", "valuation", "technical"}
    }

    base_score, score, coverage_rate, rating, deep_research_eligible = compute_score_with_spec(
        spec=strategy,
        technical_score=factor_scores["technical"],
        fundamental_score=factor_scores["fundamental"],
        valuation_score=factor_scores["valuation"],
        extra_factor_scores=extra_scores or None,
        event_delta=event_out.event_delta,
        risk_penalty=applied_penalty,
        hard_risk_triggered=bool(risks),
    )

    weights = strategy.weight_map()
    factor_details: dict[str, dict[str, float | int | bool | str | tuple[str, ...] | None]] = {}
    for name in ordered_names:
        out = outputs[name]
        val = out.score
        entry: dict[str, float | int | bool | str | tuple[str, ...] | None] = {
            "score": val,
            "weight": float(weights[name]),
            "status": factor_statuses[name].value,
            "contribution": round(weights[name] * val / 100.0, 2) if val is not None else None,
            "source_ids": out.source_ids if val is not None else (),
        }
        if out.extra_details:
            entry.update(out.extra_details)
        factor_details[name] = entry
    factor_details["event"] = {
        "score": event_out.score,
        "weight": 0.0,
        "delta": event_out.event_delta if event_out.score is not None else None,
        "status": factor_statuses["event"].value,
        "contribution": event_out.event_delta if event_out.score is not None else None,
        "source_ids": event_out.source_ids if event_out.score is not None else (),
    }

    extra_sources = [
        source_id
        for name in ordered_names
        if name not in {"technical", "fundamental", "valuation"}
        for source_id in outputs[name].source_ids
    ]
    sources = tuple(
        dict.fromkeys(
            [
                *outputs["technical"].source_ids,
                *extra_sources,
                *outputs["fundamental"].source_ids,
                *additional_source_ids,
                *outputs["valuation"].source_ids,
                *event_out.source_ids,
                *(item.source_id for item in risks),
                *penalty_sources,
            ]
        )
    )
    return ResearchScorecard(
        ts_code=ts_code,
        as_of=as_of,
        style=ResearchStyle(strategy.style),
        industry_kind=industry_kind,
        score=score,
        rating=rating,
        coverage_rate=coverage_rate,
        factor_scores=factor_scores,
        hard_risk_triggered=bool(risks),
        factor_statuses=factor_statuses,
        factor_details=factor_details,
        base_score=_clamp(base_score),
        risk_penalty=applied_penalty,
        risk_penalty_source_ids=penalty_sources,
        hard_risk_flags=risks,
        data_gaps=tuple(dict.fromkeys(gaps)),
        risk_not_covered=tuple(risk_not_covered),
        source_ids=sources,
        policy_version=strategy.policy_version,
        deep_research_eligible=deep_research_eligible,
    )
