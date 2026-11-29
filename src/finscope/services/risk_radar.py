"""Read-only, source-backed five-dimensional risk radar calculations."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from math import log, sqrt
from statistics import pstdev
from typing import Sequence

from finscope.data.models import DailyBar
from finscope.research import FinancialSnapshot, RiskCheckStatus, RiskSnapshot
from finscope.research.risk_checks import (
    EARNINGS_WARNING,
    MAJOR_NEGATIVE_ANNOUNCEMENT,
    ST_DELISTING,
)


@dataclass(frozen=True, slots=True)
class RiskRadarPoint:
    key: str
    name: str
    value: float | None
    state: str
    summary: str
    source_ids: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _not_covered(key: str, name: str, summary: str) -> RiskRadarPoint:
    return RiskRadarPoint(key, name, None, "not_covered", summary)


def _clamp(value: float, minimum: float = 0, maximum: float = 100) -> float:
    return min(maximum, max(minimum, value))


def _risk_check_point(
    snapshot: RiskSnapshot | None, *, key: str, name: str, risk_type: str,
) -> RiskRadarPoint:
    if snapshot is None:
        return _not_covered(key, name, "尚未保存可审计的风险核查快照。")
    check = next((item for item in snapshot.checks if item.risk_type == risk_type), None)
    if check is None or check.status not in {
        RiskCheckStatus.VERIFIED_PRESENT,
        RiskCheckStatus.VERIFIED_ABSENT,
    }:
        return _not_covered(key, name, "该风险维度的来源尚未完成有效核查。")
    return RiskRadarPoint(
        key,
        name,
        100.0 if check.status is RiskCheckStatus.VERIFIED_PRESENT else 8.0,
        "available",
        check.summary,
        check.source_ids,
    )


def _financial_point(financial: FinancialSnapshot | None) -> RiskRadarPoint:
    key, name = "financial", "财务健康"
    if financial is None:
        return _not_covered(key, name, "尚未保存最近报告期的财务健康数据。")
    values = (
        financial.operating_cashflow,
        financial.debt_to_asset,
        financial.current_ratio,
        financial.quick_ratio,
        financial.cash_ratio,
    )
    if any(value is None for value in values):
        return _not_covered(key, name, "财务健康关键字段不完整，不能以缺失值推定低风险。")
    operating_cashflow, debt, current, quick, cash = (float(value) for value in values)
    debt_risk = _clamp((debt - 25) / 60 * 35, maximum=35)
    current_risk = _clamp((1.8 - current) / 1.8 * 20, maximum=20)
    quick_risk = _clamp((1.5 - quick) / 1.5 * 15, maximum=15)
    cash_risk = _clamp((0.6 - cash) / 0.6 * 10, maximum=10)
    cashflow_risk = 20.0 if operating_cashflow < 0 else 0.0
    value = round(debt_risk + current_risk + quick_risk + cash_risk + cashflow_risk + 5, 1)
    return RiskRadarPoint(
        key,
        name,
        value,
        "available",
        f"负债率 {debt:.1f}%，流动比率 {current:.2f}，速动比率 {quick:.2f}，现金比率 {cash:.2f}。",
        (financial.source_id,),
    )


def _earnings_point(
    risk_snapshot: RiskSnapshot | None, financial: FinancialSnapshot | None,
) -> RiskRadarPoint:
    point = _risk_check_point(
        risk_snapshot,
        key="earnings",
        name="业绩风险",
        risk_type=EARNINGS_WARNING,
    )
    if point.state != "available" or point.value == 100 or financial is None:
        return point
    revenue_yoy = financial.revenue_yoy
    profit_yoy = financial.net_profit_yoy
    margin = financial.net_profit_margin
    if revenue_yoy is None or profit_yoy is None or margin is None:
        return point
    revenue_risk = _clamp(-float(revenue_yoy) / 40 * 20, maximum=20)
    profit_risk = _clamp(-float(profit_yoy) / 100 * 45, maximum=45)
    margin_risk = _clamp(-float(margin) / 10 * 15, maximum=15)
    value = round(_clamp(float(point.value) + revenue_risk + profit_risk + margin_risk), 1)
    return RiskRadarPoint(
        point.key,
        point.name,
        value,
        point.state,
        f"{point.summary} 营收同比 {revenue_yoy:.1f}%，净利润同比 {profit_yoy:.1f}%，净利率 {margin:.1f}%。",
        tuple(dict.fromkeys((*point.source_ids, financial.source_id))),
    )


def _market_point(bars: Sequence[DailyBar]) -> RiskRadarPoint:
    key, name = "market", "市场波动"
    ordered = sorted(bars, key=lambda item: item.traded_at)[-20:]
    if len(ordered) < 20:
        return _not_covered(key, name, "近 20 个交易日缓存不足，不能计算波动与回撤风险。")
    returns = [
        (current.close / previous.close - 1) * 100
        for previous, current in zip(ordered, ordered[1:])
        if previous.close > 0
    ]
    if len(returns) < 19:
        return _not_covered(key, name, "近 20 个交易日收益序列不完整，不能计算市场波动风险。")
    annualized_volatility = pstdev(returns) * sqrt(252)
    peak = ordered[0].close
    max_drawdown = 0.0
    for bar in ordered:
        peak = max(peak, bar.close)
        max_drawdown = max(max_drawdown, (peak - bar.close) / peak * 100)
    prior_volumes = [bar.volume for bar in ordered[:-1]]
    average_volume = sum(prior_volumes) / len(prior_volumes) if prior_volumes else 0
    volume_ratio = ordered[-1].volume / average_volume if average_volume > 0 else None
    volatility_risk = _clamp((annualized_volatility - 20) / 160 * 55, maximum=55)
    drawdown_risk = _clamp(max_drawdown / 50 * 35, maximum=35)
    volume_risk = 10.0 if volume_ratio is None or volume_ratio <= 0 else _clamp(abs(log(volume_ratio)) / log(4) * 10, maximum=10)
    value = round(volatility_risk + drawdown_risk + volume_risk, 1)
    return RiskRadarPoint(
        key,
        name,
        value,
        "available",
        f"近 20 日年化波动率 {annualized_volatility:.1f}%，最大回撤 {max_drawdown:.1f}%，最新量比 {volume_ratio:.2f}。" if volume_ratio is not None else f"近 20 日年化波动率 {annualized_volatility:.1f}%，最大回撤 {max_drawdown:.1f}%；成交量基准不足。",
        tuple(dict.fromkeys(bar.source_id for bar in ordered)),
    )


def build_risk_radar(
    *, bars: Sequence[DailyBar], financial: FinancialSnapshot | None, risk_snapshot: RiskSnapshot | None,
) -> tuple[RiskRadarPoint, ...]:
    """Return five independently auditable axes; missing data remains missing."""

    return (
        _risk_check_point(risk_snapshot, key="hard_risk", name="硬风险", risk_type=ST_DELISTING),
        _earnings_point(risk_snapshot, financial),
        _financial_point(financial),
        _market_point(bars),
        _risk_check_point(risk_snapshot, key="announcement", name="公告事件", risk_type=MAJOR_NEGATIVE_ANNOUNCEMENT),
    )
