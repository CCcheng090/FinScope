"""Moving-average crossover detection."""

from __future__ import annotations

from statistics import fmean

from finscope.data import DataProvider
from finscope.models import EventType, StockEvent


def detect_trend_changes(
    provider: DataProvider, *, short_window: int = 5, long_window: int = 20
) -> list[StockEvent]:
    """Detect a latest-bar crossover between short and long moving averages."""

    if short_window < 1:
        raise ValueError("short_window must be a positive integer")
    if long_window < 2:
        raise ValueError("long_window must be at least 2")
    if short_window >= long_window:
        raise ValueError("short_window must be smaller than long_window")

    required_bars = long_window + 1
    events: list[StockEvent] = []
    for security in provider.list_securities():
        bars = provider.get_daily_bars(security.ts_code, limit=required_bars)
        if len(bars) < required_bars:
            continue

        previous_bars, current_bars = bars[:-1], bars[1:]
        previous_short = fmean(bar.close for bar in previous_bars[-short_window:])
        previous_long = fmean(bar.close for bar in previous_bars[-long_window:])
        current_short = fmean(bar.close for bar in current_bars[-short_window:])
        current_long = fmean(bar.close for bar in current_bars[-long_window:])

        crossed_up = previous_short <= previous_long and current_short > current_long
        crossed_down = previous_short >= previous_long and current_short < current_long
        if not (crossed_up or crossed_down):
            continue

        latest = bars[-1]
        direction = "bullish" if crossed_up else "bearish"
        event_day = latest.traded_at.date().isoformat()
        events.append(
            StockEvent(
                event_id=f"trend-{security.ts_code}-{event_day}",
                ts_code=security.ts_code,
                name=security.name,
                event_type=EventType.TREND_CHANGE,
                occurred_at=latest.traded_at,
                detected_at=latest.traded_at,
                trigger_reason=(
                    f"{short_window}-day moving average crossed {direction} "
                    f"through the {long_window}-day moving average"
                ),
                trigger_value=round(current_short - current_long, 6),
                source_ids=[bar.source_id for bar in bars],
                metadata={
                    "short_window": short_window,
                    "long_window": long_window,
                    "previous_short_ma": round(previous_short, 6),
                    "previous_long_ma": round(previous_long, 6),
                    "current_short_ma": round(current_short, 6),
                    "current_long_ma": round(current_long, 6),
                    "direction": direction,
                },
            )
        )
    return sorted(events, key=lambda event: (event.occurred_at, event.ts_code))
