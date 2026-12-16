"""Deterministic A-share trading-rule precision and bar-derived risk/position metrics.

Pure standard-library calculations with zero network or LLM dependencies.
Shared between deterministic factor calculators and frozen technical fact packets
so the deterministic scorecard and every Agent see identical verified numbers.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite, sqrt
from statistics import fmean, stdev

from finscope.data.models import DailyBar


_CENT = Decimal("0.01")
_ONE = Decimal("1")
_LIQUIDITY_TRAP_YUAN = 200_000_000.0  # 2 亿 RMB empirical negative filter (t = -5.10)


def limit_ratio_for(ts_code: str, *, security_name: str | None = None) -> Decimal:
    """Return exact A-share daily price-limit ratio for a security.

    Rules:
    - BSE (.BJ or 43/83/87/88/92 prefixes): 30%
    - ChiNext (300/301) and STAR (688/689): 20% (including ST under registration rules)
    - Main-board ST / *ST securities: 5%
    - Regular Main-board A-shares: 10%
    """

    cleaned = (ts_code or "").strip().upper()
    code, _, suffix = cleaned.partition(".")
    if suffix == "BJ" or code.startswith(("43", "83", "87", "88", "92")):
        return Decimal("0.30")
    if code.startswith(("300", "301", "688", "689")):
        return Decimal("0.20")
    if security_name and "ST" in security_name.upper():
        return Decimal("0.05")
    return Decimal("0.10")


def calc_limit_prices(
    prev_close: float,
    ts_code: str,
    *,
    security_name: str | None = None,
) -> tuple[float, float, float]:
    """Compute exact A-share next-day limit-up and limit-down prices.

    Uses ``Decimal`` + ``ROUND_HALF_UP`` (exchange rounding rule) rather than
    Python's binary float ``round()`` banker's rounding (e.g. ``6.75 * 1.10``
    correctly yields ``7.43``, not ``7.42``).
    """

    if not isfinite(prev_close) or prev_close <= 0:
        raise ValueError(f"prev_close must be positive finite number, got {prev_close!r}")
    ratio = limit_ratio_for(ts_code, security_name=security_name)
    base = Decimal(str(prev_close))
    limit_up = (base * (_ONE + ratio)).quantize(_CENT, rounding=ROUND_HALF_UP)
    limit_down = (base * (_ONE - ratio)).quantize(_CENT, rounding=ROUND_HALF_UP)
    return float(limit_up), float(limit_down), float(ratio)


@dataclass(frozen=True, slots=True)
class BarRiskPositionMetrics:
    """Auditable liquidity, position, 4-tier drawdown, and limit-price metrics."""

    bar_count: int = 0
    latest_close: float | None = None
    prev_close: float | None = None
    avg_amount_20d_yuan: float | None = None
    low_liquidity_2e: bool | None = None
    chg_5d_pct: float | None = None
    zone_window_bars: int = 0
    zone_120d: float | None = None
    chase_high_warning: bool | None = None
    risk_window_bars: int = 0
    ann_vol_pct: float | None = None
    max_drawdown_pct: float | None = None
    worst_5d_pct: float | None = None
    worst_20d_pct: float | None = None
    next_limit_up: float | None = None
    next_limit_down: float | None = None
    limit_ratio: float | None = None


def compute_bar_risk_and_position_metrics(
    bars: Sequence[DailyBar],
    *,
    ts_code: str | None = None,
    security_name: str | None = None,
) -> BarRiskPositionMetrics:
    """Compute transparent position, liquidity, and 4-tier historical risk facts.

    Never fabricates values when bars are insufficient: every unavailable window
    stays ``None``.  Estimated daily turnover uses ``close * volume * 100``
    because ``DailyBar.volume`` is stored in A-share lots (1 手 = 100 股).
    """

    if not bars:
        return BarRiskPositionMetrics()

    ordered = tuple(sorted(bars, key=lambda bar: bar.traded_at))
    n = len(ordered)
    resolved_code = ts_code or ordered[-1].ts_code
    latest_close = float(ordered[-1].close)
    prev_close = float(ordered[-2].close) if n >= 2 else None

    # 1. 20-day average estimated daily amount (RMB) & <2亿 liquidity trap flag
    avg_amount_20d_yuan: float | None = None
    low_liquidity_2e: bool | None = None
    if n >= 20:
        est_amounts = [bar.close * bar.volume * 100.0 for bar in ordered[-20:]]
        avg_amount_20d_yuan = round(fmean(est_amounts), 2)
        low_liquidity_2e = avg_amount_20d_yuan < _LIQUIDITY_TRAP_YUAN

    # 2. 5-day return & trailing up-to-120-day price zone (requires >= 20 bars)
    chg_5d_pct: float | None = None
    if n >= 6 and ordered[-6].close > 0:
        chg_5d_pct = round((latest_close / ordered[-6].close - 1.0) * 100.0, 2)

    zone_window_bars = min(n, 120) if n >= 20 else 0
    zone_120d: float | None = None
    if zone_window_bars >= 20:
        win = ordered[-zone_window_bars:]
        hi = max(bar.high for bar in win)
        lo = min(bar.low for bar in win)
        if hi <= lo:
            zone_120d = 0.5
        else:
            zone_120d = round(max(0.0, min(1.0, (latest_close - lo) / (hi - lo))), 4)

    chase_high_warning: bool | None = None
    if zone_120d is not None or chg_5d_pct is not None:
        chase_high_warning = bool(
            (zone_120d is not None and zone_120d > 0.90)
            or (chg_5d_pct is not None and chg_5d_pct > 25.0)
        )

    # 3. 4-tier historical volatility & drawdown profile (trailing up to 250 bars)
    risk_win = ordered[-min(n, 250):]
    closes = [bar.close for bar in risk_win]
    risk_window_bars = len(closes)

    worst_5d_pct: float | None = None
    if len(closes) >= 6:
        ret5 = [
            (closes[i] / closes[i - 5] - 1.0) * 100.0
            for i in range(5, len(closes))
            if closes[i - 5] > 0
        ]
        if ret5:
            worst_5d_pct = round(min(ret5), 2)

    ann_vol_pct: float | None = None
    max_drawdown_pct: float | None = None
    worst_20d_pct: float | None = None
    if len(closes) >= 21:
        daily_rets = [
            closes[i] / closes[i - 1] - 1.0
            for i in range(1, len(closes))
            if closes[i - 1] > 0
        ]
        if len(daily_rets) >= 2:
            ann_vol_pct = round(stdev(daily_rets) * sqrt(252.0) * 100.0, 2)

        peak = closes[0]
        mdd = 0.0
        for close in closes:
            if close > peak:
                peak = close
            if peak > 0:
                dd = (close / peak - 1.0) * 100.0
                if dd < mdd:
                    mdd = dd
        max_drawdown_pct = round(mdd, 2)

        ret20 = [
            (closes[i] / closes[i - 20] - 1.0) * 100.0
            for i in range(20, len(closes))
            if closes[i - 20] > 0
        ]
        if ret20:
            worst_20d_pct = round(min(ret20), 2)

    # 4. Exact next-day limit-up / limit-down bounds
    next_limit_up: float | None = None
    next_limit_down: float | None = None
    limit_ratio: float | None = None
    if latest_close > 0 and resolved_code:
        try:
            next_limit_up, next_limit_down, limit_ratio = calc_limit_prices(
                latest_close, resolved_code, security_name=security_name,
            )
        except ValueError:
            pass

    return BarRiskPositionMetrics(
        bar_count=n,
        latest_close=latest_close,
        prev_close=prev_close,
        avg_amount_20d_yuan=avg_amount_20d_yuan,
        low_liquidity_2e=low_liquidity_2e,
        chg_5d_pct=chg_5d_pct,
        zone_window_bars=zone_window_bars,
        zone_120d=zone_120d,
        chase_high_warning=chase_high_warning,
        risk_window_bars=risk_window_bars,
        ann_vol_pct=ann_vol_pct,
        max_drawdown_pct=max_drawdown_pct,
        worst_5d_pct=worst_5d_pct,
        worst_20d_pct=worst_20d_pct,
        next_limit_up=next_limit_up,
        next_limit_down=next_limit_down,
        limit_ratio=limit_ratio,
    )
