"""TDD tests for the deterministic TradingView 26-indicator technical rating engine."""

from __future__ import annotations

from datetime import datetime, timedelta
import math

from finscope.data import DailyBar
from finscope.research.technical_ratings import evaluate_technical_ratings


AS_OF = datetime(2026, 12, 8)


def _bars_from_closes(closes: list[float], volumes: list[float] | None = None) -> list[DailyBar]:
    n = len(closes)
    vols = volumes or [100_000.0 + i * 500.0 for i in range(n)]
    bars: list[DailyBar] = []
    for i, c in enumerate(closes):
        prev = closes[i - 1] if i > 0 else c
        high = max(c, prev) * 1.015
        low = min(c, prev) * 0.985
        bars.append(
            DailyBar(
                ts_code="000001.SZ",
                traded_at=AS_OF - timedelta(days=n - 1 - i),
                open=prev,
                high=high,
                low=low,
                close=c,
                volume=vols[i],
                source_id=f"bar-{i}",
            )
        )
    return bars


def test_insufficient_bars_below_20_returns_none_without_fabricating() -> None:
    bars = _bars_from_closes([10.0 + i * 0.2 for i in range(19)])
    result = evaluate_technical_ratings(bars)
    assert result is None


def test_strong_uptrend_with_250_bars_computes_all_26_indicators_and_scores_strong_bull() -> None:
    # Steady uptrend with mild pullback then fresh breakout -> MAs strongly bullish & oscillators positive
    closes = [10.0 * (1.003 ** i) for i in range(250)]
    result = evaluate_technical_ratings(_bars_from_closes(closes))

    assert result is not None
    assert result.moving_averages.total_count == 15
    assert result.oscillators.total_count == 11
    assert result.summary.total_count == 26
    assert result.moving_averages.bull_count >= 13
    assert result.score >= 75.0
    assert result.rating_label == "强烈看多"


def test_strong_downtrend_scores_strong_bear() -> None:
    closes = [50.0 * (0.995 ** i) for i in range(250)]
    result = evaluate_technical_ratings(_bars_from_closes(closes))

    assert result is not None
    assert result.summary.total_count == 26
    assert result.moving_averages.bear_count >= 13
    assert result.score <= 25.0
    assert result.rating_label == "强烈看空"


def test_sideways_choppy_market_stays_near_neutral() -> None:
    # Alternating tight range around 20.0 (zero net drift, no directional breakout)
    closes = [20.0 + (0.08 if i % 2 == 0 else -0.08) for i in range(119)] + [20.0]
    result = evaluate_technical_ratings(_bars_from_closes(closes))

    assert result is not None
    assert 35.0 <= result.score <= 65.0
    assert result.rating_label in {"中立", "看多", "看空"}


def test_66_bar_window_skips_100_and_200_day_mas_honestly() -> None:
    closes = [10.0 + i * 0.15 for i in range(66)]
    result = evaluate_technical_ratings(_bars_from_closes(closes))

    assert result is not None
    # 15 total MAs minus SMA100, SMA200, EMA100, EMA200 = 11 MAs available
    assert result.moving_averages.total_count == 11
    assert result.oscillators.total_count == 11
    assert result.summary.total_count == 22
    assert result.score > 70.0
    summary_dict = result.as_compact_dict()
    assert summary_dict["ma_total"] == 11
    assert summary_dict["osc_total"] == 11
    assert summary_dict["tv_total"] == 22
