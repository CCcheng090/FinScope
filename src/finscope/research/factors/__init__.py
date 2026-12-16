"""Modular deterministic factor calculators registered by calculator_id.

Every calculator is a pure, side-effect-free function over frozen local inputs
and explicit strategy parameters.  Missing or stale data always produces
``score=None`` with explicit gaps — never a fabricated positive score.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from statistics import fmean
from typing import Any

from finscope.data.models import DailyBar
from finscope.research.a_share_rules import compute_bar_risk_and_position_metrics
from finscope.research.technical_ratings import (
    MIN_TECHNICAL_BARS,
    VoteGroupSummary,
    evaluate_technical_ratings,
    rating_label_from_raw,
    raw_to_score_100,
)


def _clamp(value: float) -> float:
    return round(min(100.0, max(0.0, value)), 2)


def _piecewise_score(value: float, points: Sequence[tuple[float, float]]) -> float:
    """Linearly interpolate a score along ascending ``(x, score)`` knots."""

    if not points:
        return 50.0
    if value <= points[0][0]:
        return float(points[0][1])
    for idx in range(1, len(points)):
        x0, y0 = points[idx - 1]
        x1, y1 = points[idx]
        if value <= x1:
            if x1 <= x0:
                return float(y1)
            ratio = (value - x0) / (x1 - x0)
            return float(y0 + ratio * (y1 - y0))
    return float(points[-1][1])


def _threshold_score(value: float, thresholds: Sequence[tuple[float, float]], floor: float = 15.0) -> float:
    for threshold, score in thresholds:
        if value >= threshold:
            return float(score)
    return float(floor)


@dataclass(frozen=True, slots=True)
class FactorOutput:
    score: float | None
    status: str  # matches FactorStatus values
    source_ids: tuple[str, ...] = ()
    gaps: tuple[str, ...] = ()
    extra_details: dict[str, Any] = field(default_factory=dict)
    event_delta: float = 0.0


@dataclass(frozen=True, slots=True)
class FactorContext:
    ts_code: str
    as_of: datetime
    industry_kind: Any
    bars: list[DailyBar]
    financial_snapshot: Any | None
    valuation_snapshot: Any | None
    verified_events: Sequence[object]
    max_age_days: int
    params: dict[str, Any]


FactorCalculatorFn = Callable[[FactorContext], FactorOutput]


def calc_technical_tv26_v1(ctx: FactorContext) -> FactorOutput:
    """TradingView 26-indicator technical rating with configurable MA/Oscillator blend."""

    if not ctx.bars:
        return FactorOutput(None, "missing", (), ("缺少日线行情",))
    ordered = sorted(ctx.bars, key=lambda item: item.traded_at)
    age_days = (ctx.as_of.date() - ordered[-1].traded_at.date()).days
    if age_days > ctx.max_age_days:
        return FactorOutput(
            None, "stale", (ordered[-1].source_id,),
            (f"日线数据已超过{ctx.max_age_days}天时效",),
        )
    if len(ordered) < MIN_TECHNICAL_BARS:
        return FactorOutput(
            None, "missing", tuple(item.source_id for item in ordered),
            (f"日线不足{MIN_TECHNICAL_BARS}个交易日，无法计算技术评级",),
        )
    result = evaluate_technical_ratings(ordered)
    if result is None:
        return FactorOutput(
            None, "missing", tuple(item.source_id for item in ordered),
            (f"日线不足{MIN_TECHNICAL_BARS}个交易日，无法计算技术评级",),
        )

    ma_w = float(ctx.params.get("ma_weight", 0.5))
    osc_w = float(ctx.params.get("osc_weight", 0.5))
    total_w = ma_w + osc_w
    if total_w <= 0:
        ma_w, osc_w = 0.5, 0.5
    else:
        ma_w, osc_w = ma_w / total_w, osc_w / total_w

    if result.moving_averages.total_count > 0 and result.oscillators.total_count > 0:
        combined_raw = ma_w * result.moving_averages.raw_score + osc_w * result.oscillators.raw_score
    elif result.moving_averages.total_count > 0:
        combined_raw = result.moving_averages.raw_score
    else:
        combined_raw = result.oscillators.raw_score

    score = raw_to_score_100(combined_raw)
    details = result.as_compact_dict()
    details["tv_score"] = score
    details["tv_rating"] = rating_label_from_raw(combined_raw)
    return FactorOutput(
        score=score,
        status="available",
        source_ids=tuple(item.source_id for item in ordered),
        gaps=(),
        extra_details=details,
    )


def calc_fundamental_nonfin_v1(ctx: FactorContext) -> FactorOutput:
    """Strict non-financial 5-indicator fundamental calculator with parameterized thresholds."""

    kind_val = getattr(ctx.industry_kind, "value", str(ctx.industry_kind))
    if kind_val == "financial":
        return FactorOutput(None, "not_covered", (), ("金融行业基本面模板未覆盖",))
    if kind_val != "non_financial":
        return FactorOutput(None, "not_covered", (), ("行业分类未覆盖，无法应用基本面模板",))
    snap = ctx.financial_snapshot
    if snap is None:
        return FactorOutput(None, "missing", (), ("缺少非金融行业基本面快照",))

    missing = [
        label
        for key, label in (
            ("revenue_yoy", "营收同比"),
            ("net_profit_yoy", "归母净利润同比"),
            ("roe", "ROE"),
            ("operating_cashflow", "经营现金流"),
            ("debt_to_asset", "资产负债率"),
        )
        if getattr(snap, key, None) is None
    ]
    if not getattr(snap, "source_verified", True):
        missing.append("基本面来源不可验证")
    age_days = (ctx.as_of.date() - snap.report_period_end.date()).days
    if age_days > ctx.max_age_days:
        missing.append(f"财报已超过{ctx.max_age_days}天时效")
    if missing:
        status = "stale" if any("超过" in item for item in missing) else "missing"
        return FactorOutput(None, status, (snap.source_id,), tuple(missing))

    rev_hi = float(ctx.params.get("revenue_yoy_high", 20.0))
    rev_mid = float(ctx.params.get("revenue_yoy_mid", 10.0))
    profit_hi = float(ctx.params.get("net_profit_yoy_high", 20.0))
    profit_mid = float(ctx.params.get("net_profit_yoy_mid", 10.0))
    roe_hi = float(ctx.params.get("roe_high", 15.0))
    roe_mid = float(ctx.params.get("roe_mid", 10.0))
    roe_low = float(ctx.params.get("roe_low", 5.0))
    ocf_pos = float(ctx.params.get("positive_ocf_score", 80.0))
    ocf_neg = float(ctx.params.get("negative_ocf_score", 20.0))

    values = (
        _threshold_score(snap.revenue_yoy, ((rev_hi, 100), (rev_mid, 75), (0, 50))),
        _threshold_score(snap.net_profit_yoy, ((profit_hi, 100), (profit_mid, 75), (0, 50))),
        _threshold_score(snap.roe, ((roe_hi, 100), (roe_mid, 75), (roe_low, 55))),
        ocf_pos if snap.operating_cashflow > 0 else ocf_neg,
        _threshold_score(100 - snap.debt_to_asset, ((60, 100), (40, 75), (20, 50))),
    )
    return FactorOutput(
        score=_clamp(fmean(values)),
        status="available",
        source_ids=(snap.source_id,),
        gaps=(),
    )


def calc_valuation_exact_peer_v1(ctx: FactorContext) -> FactorOutput:
    """Verified exact-industry PE/PB peer percentile valuation calculator."""

    snap = ctx.valuation_snapshot
    if snap is None:
        return FactorOutput(None, "not_covered", (), ())
    min_peers = int(ctx.params.get("min_effective_peers", 10))
    val_time = getattr(snap, "as_of", None)
    percentiles = (
        (getattr(snap, "industry_pe_percentile", None), getattr(snap, "pe_peer_count", None)),
        (getattr(snap, "industry_pb_percentile", None), getattr(snap, "pb_peer_count", None)),
    )
    valid = [
        float(p)
        for p, cnt in percentiles
        if p is not None and isinstance(cnt, int) and cnt >= min_peers
    ]
    sources = getattr(snap, "source_ids", ())
    source_verified = getattr(snap, "source_verified", False) is True
    peer_evidence_source_id = getattr(snap, "peer_evidence_source_id", None)
    peer_contract_valid = (
        (getattr(snap, "valuation_method", None), getattr(snap, "valuation_method_version", None))
        in {
            ("tushare_daily_basic_exact_industry", "v1"),
            ("eastmoney_clist_exact_industry", "v1"),
            ("sina_hq_node_exact_industry", "v1"),
            ("tencent_qt_exact_industry", "v1"),
        }
        and peer_evidence_source_id in sources
    )
    if (
        source_verified
        and peer_contract_valid
        and val_time
        and valid
        and sources
        and 0 <= (ctx.as_of.date() - val_time.date()).days <= ctx.max_age_days
    ):
        return FactorOutput(
            score=_clamp(100.0 * (1.0 - fmean(valid))),
            status="available",
            source_ids=tuple(str(item) for item in sources),
            gaps=(),
        )
    gap = "估值来源不可验证" if not source_verified else "估值缺少可验证的同行分位证据"
    return FactorOutput(None, "not_covered", (), (gap,))


def calc_event_official_v1(ctx: FactorContext) -> FactorOutput:
    """Bounded deterministic official announcement impulse calculator."""

    step_delta = float(ctx.params.get("step_delta", 8.0))
    max_abs = float(ctx.params.get("max_abs_delta", 15.0))
    anchor = float(ctx.params.get("neutral_anchor", 50.0))

    official_kinds = {"official_announcement", "company_announcement", "performance_forecast"}
    eligible: list[object] = []
    without_contract = False
    for item in ctx.verified_events:
        occurred_at = getattr(item, "occurred_at", None)
        if (
            getattr(item, "verified", False) is not True
            or getattr(item, "ts_code", None) != ctx.ts_code
            or str(getattr(item, "kind", "")).lower() not in official_kinds
            or not isinstance(occurred_at, datetime)
            or not getattr(item, "source_id", "")
        ):
            continue
        age_days = (ctx.as_of.date() - occurred_at.date()).days
        if not 0 <= age_days <= ctx.max_age_days:
            continue
        impact = getattr(item, "deterministic_impact", None)
        rule_ver = getattr(item, "impact_rule_version", None)
        if impact not in {"positive", "negative", "neutral"} or not isinstance(rule_ver, str) or not rule_ver.strip():
            without_contract = True
            continue
        eligible.append(item)

    impacts = [str(getattr(item, "deterministic_impact", "")).lower() for item in eligible]
    sources = tuple(dict.fromkeys(str(getattr(item, "source_id")) for item in eligible))
    if impacts:
        raw_delta = step_delta * impacts.count("positive") - step_delta * impacts.count("negative")
        event_delta = round(max(-max_abs, min(max_abs, raw_delta)), 2)
        return FactorOutput(
            score=_clamp(anchor + event_delta),
            status="available",
            source_ids=sources,
            gaps=(),
            event_delta=event_delta,
        )
    if without_contract:
        gap = "事件缺少确定性影响及规则版本，不计入事件评分"
    elif ctx.verified_events:
        gap = "没有时效内且可验证的官方公告，事件因子未覆盖"
    else:
        gap = "事件数据未覆盖或无可验证公告，事件因子未覆盖"
    return FactorOutput(None, "not_covered", (), (gap,), event_delta=0.0)


def calc_liquidity_position_v1(ctx: FactorContext) -> FactorOutput:
    """A-share liquidity (<2亿 trap) and anti-chase (120d zone + 5d gain) guard."""

    if not ctx.bars:
        return FactorOutput(None, "missing", (), ("缺少日线行情，量位防线未覆盖",))
    ordered = sorted(ctx.bars, key=lambda item: item.traded_at)
    age_days = (ctx.as_of.date() - ordered[-1].traded_at.date()).days
    if age_days > ctx.max_age_days:
        return FactorOutput(
            None, "stale", (ordered[-1].source_id,),
            (f"日线数据已超过{ctx.max_age_days}天时效，量位防线失效",),
        )
    if len(ordered) < 20:
        return FactorOutput(
            None, "missing", tuple(item.source_id for item in ordered),
            ("日线不足20个交易日，无法计算量位防线",),
        )

    metrics = compute_bar_risk_and_position_metrics(ordered, ts_code=ctx.ts_code)
    if metrics.avg_amount_20d_yuan is None or metrics.zone_120d is None:
        return FactorOutput(
            None, "missing", tuple(item.source_id for item in ordered),
            ("日线不足20个交易日，无法计算量位防线",),
        )

    trap_yuan = float(ctx.params.get("trap_amount_yuan", 200_000_000.0))
    caution_yuan = float(ctx.params.get("caution_amount_yuan", 500_000_000.0))
    healthy_yuan = float(ctx.params.get("healthy_amount_yuan", 1_500_000_000.0))
    trap_cap = float(ctx.params.get("trap_cap_score", 42.0))
    overheat_5d = float(ctx.params.get("overheat_5d_pct", 25.0))
    elevated_5d = float(ctx.params.get("elevated_5d_pct", 15.0))

    # 1. Liquidity quality (55%): empirically calibrated to penalize <2亿 traps (t = -5.10)
    liq_score = _piecewise_score(
        metrics.avg_amount_20d_yuan,
        (
            (trap_yuan * 0.25, 15.0),
            (trap_yuan, 35.0),
            (caution_yuan, 62.0),
            (healthy_yuan, 85.0),
            (healthy_yuan * 3.0, 92.0),
        ),
    )

    # 2. 120d price zone & 5d chase-high dampener (45%)
    pos_score = _piecewise_score(
        metrics.zone_120d,
        (
            (0.0, 68.0),
            (0.25, 80.0),
            (0.75, 80.0),
            (0.90, 48.0),
            (1.0, 20.0),
        ),
    )
    if metrics.chg_5d_pct is not None:
        if metrics.chg_5d_pct > overheat_5d:
            pos_score -= min(32.0, 16.0 + (metrics.chg_5d_pct - overheat_5d) * 1.4)
        elif metrics.chg_5d_pct > elevated_5d:
            pos_score -= (metrics.chg_5d_pct - elevated_5d) * 1.1
        elif metrics.chg_5d_pct < -15.0:
            pos_score -= min(12.0, (-15.0 - metrics.chg_5d_pct) * 0.8)
    pos_score = max(10.0, pos_score)

    combined = 0.55 * liq_score + 0.45 * pos_score
    if metrics.avg_amount_20d_yuan < trap_yuan:
        combined = min(combined, trap_cap)

    details: dict[str, Any] = {
        "avg_amount_20d_yi": round(metrics.avg_amount_20d_yuan / 1e8, 2),
        "low_liquidity_2e": bool(metrics.low_liquidity_2e),
        "zone_120d": metrics.zone_120d,
        "zone_window_bars": metrics.zone_window_bars,
        "chg_5d_pct": metrics.chg_5d_pct,
        "chase_high_warning": bool(metrics.chase_high_warning),
    }
    return FactorOutput(
        score=_clamp(combined),
        status="available",
        source_ids=tuple(item.source_id for item in ordered),
        gaps=(),
        extra_details=details,
    )


def calc_risk_lowvol_v1(ctx: FactorContext) -> FactorOutput:
    """4-tier historical volatility & drawdown defense calculator (ann_vol, MDD, worst 5d/20d)."""

    if not ctx.bars:
        return FactorOutput(None, "missing", (), ("缺少日线行情，低波回撤因子未覆盖",))
    ordered = sorted(ctx.bars, key=lambda item: item.traded_at)
    age_days = (ctx.as_of.date() - ordered[-1].traded_at.date()).days
    if age_days > ctx.max_age_days:
        return FactorOutput(
            None, "stale", (ordered[-1].source_id,),
            (f"日线数据已超过{ctx.max_age_days}天时效，低波回撤因子失效",),
        )
    if len(ordered) < 21:
        return FactorOutput(
            None, "missing", tuple(item.source_id for item in ordered),
            ("日线不足21个交易日，无法计算四层历史回撤指标",),
        )

    metrics = compute_bar_risk_and_position_metrics(ordered, ts_code=ctx.ts_code)
    if (
        metrics.ann_vol_pct is None
        or metrics.max_drawdown_pct is None
        or metrics.worst_5d_pct is None
        or metrics.worst_20d_pct is None
    ):
        return FactorOutput(
            None, "missing", tuple(item.source_id for item in ordered),
            ("日线波动与回撤样本不足，低波回撤因子未覆盖",),
        )

    vol_score = _piecewise_score(
        metrics.ann_vol_pct,
        ((15.0, 96.0), (22.0, 84.0), (32.0, 64.0), (45.0, 40.0), (65.0, 15.0)),
    )
    mdd_score = _piecewise_score(
        abs(min(0.0, metrics.max_drawdown_pct)),
        ((10.0, 96.0), (18.0, 82.0), (28.0, 62.0), (42.0, 36.0), (60.0, 15.0)),
    )
    w20_score = _piecewise_score(
        abs(min(0.0, metrics.worst_20d_pct)),
        ((7.0, 96.0), (13.0, 80.0), (22.0, 58.0), (32.0, 34.0), (45.0, 15.0)),
    )
    w5_score = _piecewise_score(
        abs(min(0.0, metrics.worst_5d_pct)),
        ((4.0, 96.0), (9.0, 80.0), (16.0, 56.0), (25.0, 30.0), (35.0, 15.0)),
    )
    combined = 0.30 * vol_score + 0.30 * mdd_score + 0.25 * w20_score + 0.15 * w5_score

    details: dict[str, Any] = {
        "risk_window_bars": metrics.risk_window_bars,
        "ann_vol_pct": metrics.ann_vol_pct,
        "max_drawdown_pct": metrics.max_drawdown_pct,
        "worst_5d_pct": metrics.worst_5d_pct,
        "worst_20d_pct": metrics.worst_20d_pct,
    }
    return FactorOutput(
        score=_clamp(combined),
        status="available",
        source_ids=tuple(item.source_id for item in ordered),
        gaps=(),
        extra_details=details,
    )


class FactorRegistry:
    """Registry of deterministic, auditable factor calculators."""

    def __init__(self) -> None:
        self._calculators: dict[str, FactorCalculatorFn] = {
            "tv_26_v1": calc_technical_tv26_v1,
            "fundamental_nonfin_v1": calc_fundamental_nonfin_v1,
            "valuation_exact_peer_v1": calc_valuation_exact_peer_v1,
            "event_official_v1": calc_event_official_v1,
            "liquidity_position_v1": calc_liquidity_position_v1,
            "risk_lowvol_v1": calc_risk_lowvol_v1,
        }

    def register(self, calculator_id: str, fn: FactorCalculatorFn) -> None:
        cleaned = calculator_id.strip()
        if not cleaned:
            raise ValueError("calculator_id must not be blank")
        self._calculators[cleaned] = fn

    def get(self, calculator_id: str) -> FactorCalculatorFn:
        if calculator_id not in self._calculators:
            raise KeyError(f"Unknown factor calculator: {calculator_id}")
        return self._calculators[calculator_id]

    def list_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._calculators))


DEFAULT_FACTOR_REGISTRY = FactorRegistry()
