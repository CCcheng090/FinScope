"""Deterministic TradingView-aligned 26-indicator technical rating engine.

Implements TradingView's Technical Ratings specification (support/solutions/43000614331):
  - 15 Moving Averages: SMA(10/20/30/50/100/200), EMA(10/20/30/50/100/200),
    HMA(9), VWMA(20), Ichimoku Cloud(9,26,52).
  - 11 Oscillators: RSI(14), Stochastic(14,3,3), CCI(20), ADX(14),
    Awesome Oscillator, Momentum(10), MACD(12,26,9), Stoch RSI(3,3,14,14),
    Williams %R(14), Bull Bear Power(13), Ultimate Oscillator(7,14,28).

Every indicator casts a discrete vote in {-1 (看空), 0 (中立), +1 (看多)} only when
the available bar history covers its exact lookback window. Missing long-window
indicators are omitted rather than fabricated.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import exp, isfinite, log, sqrt

from finscope.data.models import DailyBar


MIN_TECHNICAL_BARS = 20


def rating_label_from_raw(raw_score: float) -> str:
    """Map TradingView normalized [-1, +1] score to the 5-tier Chinese directional label."""

    if raw_score > 0.5:
        return "强烈看多"
    if raw_score > 0.1:
        return "看多"
    if raw_score >= -0.1:
        return "中立"
    if raw_score >= -0.5:
        return "看空"
    return "强烈看空"


def raw_to_score_100(raw_score: float) -> float:
    """Linearly map [-1.0, +1.0] to [0.0, 100.0] (thresholds -> 25/45/55/75)."""

    clamped = max(-1.0, min(1.0, raw_score))
    return round((clamped + 1.0) * 50.0, 2)


@dataclass(frozen=True, slots=True)
class VoteGroupSummary:
    bull_count: int
    neutral_count: int
    bear_count: int
    total_count: int
    raw_score: float
    score: float
    rating_label: str


@dataclass(frozen=True, slots=True)
class TechnicalRatingResult:
    oscillators: VoteGroupSummary
    moving_averages: VoteGroupSummary
    summary: VoteGroupSummary
    bar_count: int

    @property
    def score(self) -> float:
        return self.summary.score

    @property
    def raw_score(self) -> float:
        return self.summary.raw_score

    @property
    def rating_label(self) -> str:
        return self.summary.rating_label

    def as_compact_dict(self) -> dict[str, float | int | str]:
        """Return compact vote counts suitable for embedding in scorecard factor_details."""

        return {
            "osc_bull": self.oscillators.bull_count,
            "osc_neutral": self.oscillators.neutral_count,
            "osc_bear": self.oscillators.bear_count,
            "osc_total": self.oscillators.total_count,
            "osc_score": self.oscillators.score,
            "osc_rating": self.oscillators.rating_label,
            "ma_bull": self.moving_averages.bull_count,
            "ma_neutral": self.moving_averages.neutral_count,
            "ma_bear": self.moving_averages.bear_count,
            "ma_total": self.moving_averages.total_count,
            "ma_score": self.moving_averages.score,
            "ma_rating": self.moving_averages.rating_label,
            "tv_bull": self.summary.bull_count,
            "tv_neutral": self.summary.neutral_count,
            "tv_bear": self.summary.bear_count,
            "tv_total": self.summary.total_count,
            "tv_score": self.summary.score,
            "tv_rating": self.summary.rating_label,
        }


# ---------------------------------------------------------------------------
# Pure deterministic math helpers
# ---------------------------------------------------------------------------

def _sma_last(values: Sequence[float], period: int) -> float | None:
    if len(values) < period or period <= 0:
        return None
    return sum(values[-period:]) / period


def _sma_series(values: Sequence[float], period: int) -> list[float | None]:
    n = len(values)
    out: list[float | None] = [None] * n
    if n < period or period <= 0:
        return out
    running = sum(values[:period])
    out[period - 1] = running / period
    for i in range(period, n):
        running += values[i] - values[i - period]
        out[i] = running / period
    return out


def _ema_series(values: Sequence[float], period: int) -> list[float | None]:
    n = len(values)
    out: list[float | None] = [None] * n
    if n < period or period <= 0:
        return out
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    alpha = 2.0 / (period + 1)
    prev = seed
    for i in range(period, n):
        prev = values[i] * alpha + prev * (1.0 - alpha)
        out[i] = prev
    return out


def _rma_series(values: Sequence[float], period: int) -> list[float | None]:
    """Wilder's RMA smoothing (used by RSI and ADX)."""

    n = len(values)
    out: list[float | None] = [None] * n
    if n < period or period <= 0:
        return out
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    alpha = 1.0 / period
    for i in range(period, n):
        prev = values[i] * alpha + prev * (1.0 - alpha)
        out[i] = prev
    return out


def _wma_last(values: Sequence[float], period: int) -> float | None:
    if len(values) < period or period <= 0:
        return None
    denom = period * (period + 1) / 2.0
    total = 0.0
    start = len(values) - period
    for idx in range(period):
        total += values[start + idx] * (idx + 1)
    return total / denom


def _hma_last(closes: Sequence[float], period: int = 9) -> float | None:
    half = max(1, period // 2)
    sqrt_p = max(1, int(round(sqrt(period))))
    if len(closes) < period + sqrt_p - 1:
        return None
    window = closes[-(period + sqrt_p - 1) :]
    use_log = all(v > 0 for v in window)
    series = [log(v) for v in window] if use_log else list(window)
    diff_series: list[float] = []
    # Compute last sqrt_p values of (2 * WMA(half) - WMA(period)) in log-space for scale invariance
    for offset in range(sqrt_p):
        end = len(series) - (sqrt_p - 1 - offset)
        w_half = _wma_last(series[:end], half)
        w_full = _wma_last(series[:end], period)
        if w_half is None or w_full is None:
            return None
        diff_series.append(2.0 * w_half - w_full)
    result = _wma_last(diff_series, sqrt_p)
    if result is None:
        return None
    return exp(result) if use_log else result


def _vwma_last(closes: Sequence[float], volumes: Sequence[float], period: int = 20) -> float | None:
    if len(closes) < period or len(volumes) < period:
        return None
    c_win = closes[-period:]
    v_win = volumes[-period:]
    total_v = sum(v_win)
    if total_v <= 0:
        return None
    return sum(c * v for c, v in zip(c_win, v_win)) / total_v


def _vote_vs_ma(close: float, ma: float | None, rel_eps: float = 0.001) -> int | None:
    if ma is None or not isfinite(ma) or ma == 0:
        return None
    diff_ratio = (close - ma) / abs(ma)
    if diff_ratio > rel_eps:
        return 1
    if diff_ratio < -rel_eps:
        return -1
    return 0


# ---------------------------------------------------------------------------
# Group 1: 15 Moving Averages
# ---------------------------------------------------------------------------

def _moving_average_votes(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    volumes: Sequence[float],
) -> list[int]:
    votes: list[int] = []
    last_close = closes[-1]

    # 6 SMAs + 6 EMAs
    for period in (10, 20, 30, 50, 100, 200):
        v_sma = _vote_vs_ma(last_close, _sma_last(closes, period))
        if v_sma is not None:
            votes.append(v_sma)
        ema_vals = _ema_series(closes, period)
        v_ema = _vote_vs_ma(last_close, ema_vals[-1] if ema_vals else None)
        if v_ema is not None:
            votes.append(v_ema)

    # HMA(9)
    v_hma = _vote_vs_ma(last_close, _hma_last(closes, 9))
    if v_hma is not None:
        votes.append(v_hma)

    # VWMA(20)
    v_vwma = _vote_vs_ma(last_close, _vwma_last(closes, volumes, 20))
    if v_vwma is not None:
        votes.append(v_vwma)

    # Ichimoku Cloud (9, 26, 52)
    if len(closes) >= 52:
        conv = (max(highs[-9:]) + min(lows[-9:])) / 2.0
        base = (max(highs[-26:]) + min(lows[-26:])) / 2.0
        lead_a = (conv + base) / 2.0
        lead_b = (max(highs[-52:]) + min(lows[-52:])) / 2.0
        if lead_a > lead_b and last_close > lead_a and conv > base:
            votes.append(1)
        elif lead_a < lead_b and last_close < lead_a and conv < base:
            votes.append(-1)
        else:
            votes.append(0)

    return votes


# ---------------------------------------------------------------------------
# Group 2: 11 Oscillators
# ---------------------------------------------------------------------------

def _rsi_series(closes: Sequence[float], period: int = 14) -> list[float | None]:
    n = len(closes)
    if n < period + 1:
        return [None] * n
    gains = [0.0] * (n - 1)
    losses = [0.0] * (n - 1)
    for i in range(1, n):
        delta = closes[i] - closes[i - 1]
        if delta > 0:
            gains[i - 1] = delta
        elif delta < 0:
            losses[i - 1] = -delta
    avg_g = _rma_series(gains, period)
    avg_l = _rma_series(losses, period)
    out: list[float | None] = [None] * n
    for i in range(1, n):
        g = avg_g[i - 1]
        l = avg_l[i - 1]
        if g is None or l is None:
            continue
        if l == 0:
            out[i] = 100.0 if g > 0 else 50.0
        else:
            rs = g / l
            out[i] = 100.0 - (100.0 / (1.0 + rs))
    return out


def _oscillator_votes(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
) -> list[int]:
    n = len(closes)
    votes: list[int] = []

    # 1. RSI(14)
    rsi_vals = _rsi_series(closes, 14)
    if n >= 16 and rsi_vals[-1] is not None and rsi_vals[-2] is not None:
        r_now, r_prev = rsi_vals[-1], rsi_vals[-2]
        if r_now < 30.0 and r_now > r_prev + 0.5:
            votes.append(1)
        elif r_now > 70.0 and r_now < r_prev - 0.5:
            votes.append(-1)
        else:
            votes.append(0)

    # 2. Stochastic %K(14, 3, 3)
    if n >= 20:
        raw_k: list[float] = []
        for i in range(13, n):
            hh = max(highs[i - 13 : i + 1])
            ll = min(lows[i - 13 : i + 1])
            raw_k.append(50.0 if hh == ll else (closes[i] - ll) / (hh - ll) * 100.0)
        smooth_k = [v for v in _sma_series(raw_k, 3) if v is not None]
        smooth_d = [v for v in _sma_series(smooth_k, 3) if v is not None]
        if smooth_k and smooth_d:
            k_now, d_now = smooth_k[-1], smooth_d[-1]
            if k_now < 20.0 and d_now < 20.0 and k_now > d_now + 0.5:
                votes.append(1)
            elif k_now > 80.0 and d_now > 80.0 and k_now < d_now - 0.5:
                votes.append(-1)
            else:
                votes.append(0)

    # 3. CCI(20)
    if n >= 21:
        tp = [(h + l + c) / 3.0 for h, l, c in zip(highs, lows, closes)]
        cci_pair: list[float] = []
        for end in (n - 1, n):
            win = tp[end - 20 : end]
            mean_tp = sum(win) / 20.0
            mean_dev = sum(abs(v - mean_tp) for v in win) / 20.0
            cci_pair.append(0.0 if mean_dev == 0 else (win[-1] - mean_tp) / (0.015 * mean_dev))
        c_prev, c_now = cci_pair[0], cci_pair[1]
        if c_now < -100.0 and c_now > c_prev + 2.0:
            votes.append(1)
        elif c_now > 100.0 and c_now < c_prev - 2.0:
            votes.append(-1)
        else:
            votes.append(0)

    # 4. ADX(14) with +DI / -DI
    if n >= 29:
        tr_list: list[float] = []
        plus_dm: list[float] = []
        minus_dm: list[float] = []
        for i in range(1, n):
            up = highs[i] - highs[i - 1]
            down = lows[i - 1] - lows[i]
            plus_dm.append(up if (up > down and up > 0) else 0.0)
            minus_dm.append(down if (down > up and down > 0) else 0.0)
            tr_list.append(
                max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
            )
        atr = _rma_series(tr_list, 14)
        p_sm = _rma_series(plus_dm, 14)
        m_sm = _rma_series(minus_dm, 14)
        dx_list: list[float] = []
        p_di_series: list[float] = []
        m_di_series: list[float] = []
        for a, p, m in zip(atr, p_sm, m_sm):
            if a is None or p is None or m is None:
                continue
            p_di = 0.0 if a == 0 else 100.0 * p / a
            m_di = 0.0 if a == 0 else 100.0 * m / a
            p_di_series.append(p_di)
            m_di_series.append(m_di)
            denom = p_di + m_di
            dx_list.append(0.0 if denom == 0 else 100.0 * abs(p_di - m_di) / denom)
        adx_series = _rma_series(dx_list, 14)
        if adx_series and adx_series[-1] is not None and len(p_di_series) >= 2:
            adx_now = adx_series[-1]
            if adx_now > 20.0 and p_di_series[-1] > m_di_series[-1]:
                votes.append(1)
            elif adx_now > 20.0 and m_di_series[-1] > p_di_series[-1]:
                votes.append(-1)
            else:
                votes.append(0)

    # 5. Awesome Oscillator (scale-invariant percentage (SMA5 - SMA34) / SMA34)
    if n >= 36:
        hl2 = [(h + l) / 2.0 for h, l in zip(highs, lows)]
        s5 = _sma_series(hl2, 5)
        s34 = _sma_series(hl2, 34)
        ao = [
            ((a - b) / b) * 100.0
            for a, b in zip(s5, s34)
            if a is not None and b is not None and b > 0
        ]
        if len(ao) >= 3:
            ao_now, ao_prev, ao_prev2 = ao[-1], ao[-2], ao[-3]
            bull_cross = ao_prev <= 0 < ao_now
            bear_cross = ao_prev >= 0 > ao_now
            bull_saucer = ao_now > 0 and ao_prev > 0 and ao_now > ao_prev + 1e-4 and ao_prev < ao_prev2
            bear_saucer = ao_now < 0 and ao_prev < 0 and ao_now < ao_prev - 1e-4 and ao_prev > ao_prev2
            bull_mom = ao_now > 0.1 and ao_now > ao_prev + 1e-4
            bear_mom = ao_now < -0.1 and ao_now < ao_prev - 1e-4
            if bull_cross or bull_saucer or bull_mom:
                votes.append(1)
            elif bear_cross or bear_saucer or bear_mom:
                votes.append(-1)
            else:
                votes.append(0)

    # 6. Momentum(10) — scale-invariant percentage rate of change
    if n >= 12 and closes[-11] > 0 and closes[-12] > 0:
        roc_now = (closes[-1] / closes[-11] - 1.0) * 100.0
        roc_prev = (closes[-2] / closes[-12] - 1.0) * 100.0
        if roc_now > 0.25 and roc_now >= roc_prev - 1e-4:
            votes.append(1)
        elif roc_now < -0.25 and roc_now <= roc_prev + 1e-4:
            votes.append(-1)
        else:
            votes.append(0)

    # 7. MACD(12, 26, 9) — percentage MACD (PPO) for scale invariance
    if n >= 35:
        e12 = _ema_series(closes, 12)
        e26 = _ema_series(closes, 26)
        ppo_line = [
            ((a - b) / b) * 100.0
            for a, b in zip(e12, e26)
            if a is not None and b is not None and b > 0
        ]
        sig_line = _ema_series(ppo_line, 9)
        if sig_line and sig_line[-1] is not None:
            m_now, s_now = ppo_line[-1], sig_line[-1]
            diff = m_now - s_now
            if diff > 1e-4:
                votes.append(1)
            elif diff < -1e-4:
                votes.append(-1)
            elif m_now > 0.1:
                votes.append(1)
            elif m_now < -0.1:
                votes.append(-1)
            else:
                votes.append(0)

    # 8. Stochastic RSI (3, 3, 14, 14)
    valid_rsi = [v for v in rsi_vals if v is not None]
    if len(valid_rsi) >= 19:
        raw_srsi: list[float] = []
        for i in range(13, len(valid_rsi)):
            win = valid_rsi[i - 13 : i + 1]
            hi, lo = max(win), min(win)
            raw_srsi.append(50.0 if hi == lo else (valid_rsi[i] - lo) / (hi - lo) * 100.0)
        k_s = [v for v in _sma_series(raw_srsi, 3) if v is not None]
        d_s = [v for v in _sma_series(k_s, 3) if v is not None]
        if k_s and d_s:
            k_now, d_now = k_s[-1], d_s[-1]
            e20 = _ema_series(closes, 20)[-1]
            uptrend = e20 is not None and closes[-1] >= e20
            downtrend = e20 is not None and closes[-1] < e20
            if downtrend and k_now < 20.0 and d_now < 20.0 and k_now > d_now + 0.5:
                votes.append(1)
            elif uptrend and k_now > 80.0 and d_now > 80.0 and k_now < d_now - 0.5:
                votes.append(-1)
            else:
                votes.append(0)

    # 9. Williams %R(14)
    if n >= 15:
        wr_pair: list[float] = []
        for end in (n - 1, n):
            hh = max(highs[end - 14 : end])
            ll = min(lows[end - 14 : end])
            wr_pair.append(-50.0 if hh == ll else (hh - closes[end - 1]) / (hh - ll) * -100.0)
        w_prev, w_now = wr_pair[0], wr_pair[1]
        if w_now < -80.0 and w_now > w_prev + 0.5:
            votes.append(1)
        elif w_now > -20.0 and w_now < w_prev - 0.5:
            votes.append(-1)
        else:
            votes.append(0)

    # 10. Bull Bear Power(13) — normalized by EMA(13)
    if n >= 15:
        e13 = _ema_series(closes, 13)
        if e13[-1] is not None and e13[-2] is not None and e13[-1] > 0 and e13[-2] > 0:
            ema_now, ema_prev = e13[-1], e13[-2]
            bull_now = (highs[-1] - ema_now) / ema_now
            bull_prev = (highs[-2] - ema_prev) / ema_prev
            bear_now = (lows[-1] - ema_now) / ema_now
            bear_prev = (lows[-2] - ema_prev) / ema_prev
            if ema_now > ema_prev and bear_now < 0 and bear_now > bear_prev + 1e-4:
                votes.append(1)
            elif ema_now < ema_prev and bull_now > 0 and bull_now < bull_prev - 1e-4:
                votes.append(-1)
            else:
                votes.append(0)

    # 11. Ultimate Oscillator (7, 14, 28)
    if n >= 29:
        bp_list: list[float] = []
        tr_list_uo: list[float] = []
        for i in range(1, n):
            low_min = min(lows[i], closes[i - 1])
            high_max = max(highs[i], closes[i - 1])
            bp_list.append(closes[i] - low_min)
            tr_list_uo.append(high_max - low_min)

        def _avg_ratio(period: int) -> float | None:
            tr_sum = sum(tr_list_uo[-period:])
            if tr_sum <= 0:
                return None
            return sum(bp_list[-period:]) / tr_sum

        a7, a14, a28 = _avg_ratio(7), _avg_ratio(14), _avg_ratio(28)
        if a7 is not None and a14 is not None and a28 is not None:
            uo = 100.0 * (4.0 * a7 + 2.0 * a14 + a28) / 7.0
            if uo > 70.0:
                votes.append(1)
            elif uo < 30.0:
                votes.append(-1)
            else:
                votes.append(0)

    return votes


def _summarize_votes(votes: Sequence[int]) -> VoteGroupSummary:
    total = len(votes)
    bull = sum(1 for v in votes if v > 0)
    bear = sum(1 for v in votes if v < 0)
    neutral = total - bull - bear
    raw = (bull - bear) / total if total > 0 else 0.0
    return VoteGroupSummary(
        bull_count=bull,
        neutral_count=neutral,
        bear_count=bear,
        total_count=total,
        raw_score=round(raw, 4),
        score=raw_to_score_100(raw),
        rating_label=rating_label_from_raw(raw),
    )


def evaluate_technical_ratings(bars: Sequence[DailyBar]) -> TechnicalRatingResult | None:
    """Evaluate TradingView 26-indicator technical ratings from sorted daily OHLCV bars.

    Returns ``None`` when fewer than 20 trading days are available so fresh IPOs
    never produce noisy or fabricated directional scores.
    """

    if len(bars) < MIN_TECHNICAL_BARS:
        return None
    ordered = sorted(bars, key=lambda item: item.traded_at)
    highs = [float(b.high) for b in ordered]
    lows = [float(b.low) for b in ordered]
    closes = [float(b.close) for b in ordered]
    volumes = [float(b.volume) for b in ordered]

    ma_votes = _moving_average_votes(highs, lows, closes, volumes)
    osc_votes = _oscillator_votes(highs, lows, closes)
    if not ma_votes and not osc_votes:
        return None

    ma_summary = _summarize_votes(ma_votes)
    osc_summary = _summarize_votes(osc_votes)

    # TradingView Summary gives Moving Averages and Oscillators equal 50/50 weight
    # when both groups have votes.
    if ma_summary.total_count > 0 and osc_summary.total_count > 0:
        combined_raw = 0.5 * ma_summary.raw_score + 0.5 * osc_summary.raw_score
    elif ma_summary.total_count > 0:
        combined_raw = ma_summary.raw_score
    else:
        combined_raw = osc_summary.raw_score

    summary = VoteGroupSummary(
        bull_count=ma_summary.bull_count + osc_summary.bull_count,
        neutral_count=ma_summary.neutral_count + osc_summary.neutral_count,
        bear_count=ma_summary.bear_count + osc_summary.bear_count,
        total_count=ma_summary.total_count + osc_summary.total_count,
        raw_score=round(combined_raw, 4),
        score=raw_to_score_100(combined_raw),
        rating_label=rating_label_from_raw(combined_raw),
    )
    return TechnicalRatingResult(
        oscillators=osc_summary,
        moving_averages=ma_summary,
        summary=summary,
        bar_count=len(ordered),
    )
