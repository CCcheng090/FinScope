"""Deterministic volume anomaly detection."""

from __future__ import annotations

from statistics import fmean

from finscope.data import DataProvider
from finscope.models import EventType, StockEvent


def detect_volume_anomalies(
    provider: DataProvider,
    *,
    lookback: int = 5,
    threshold: float = 2.0,
) -> list[StockEvent]:
    """Detect latest bars whose volume exceeds the preceding mean by a ratio."""

    if lookback < 1:
        raise ValueError("lookback must be a positive integer")
    if threshold <= 0:
        raise ValueError("threshold must be positive")

    events: list[StockEvent] = []
    for security in provider.list_securities():
        bars = provider.get_daily_bars(security.ts_code, limit=lookback + 1)
        if len(bars) < lookback + 1:
            continue

        latest = bars[-1]
        baseline_volume = fmean(bar.volume for bar in bars[:-1])
        if baseline_volume <= 0:
            continue

        ratio = latest.volume / baseline_volume
        if ratio < threshold:
            continue

        rounded_ratio = round(ratio, 4)
        event_day = latest.traded_at.date().isoformat()
        events.append(
            StockEvent(
                event_id=f"volume-{security.ts_code}-{event_day}",
                ts_code=security.ts_code,
                name=security.name,
                event_type=EventType.VOLUME_ANOMALY,
                occurred_at=latest.traded_at,
                detected_at=latest.traded_at,
                trigger_reason=(
                    f"Latest volume is {rounded_ratio:.2f} times the preceding "
                    f"{lookback}-day average"
                ),
                trigger_value=rounded_ratio,
                source_ids=[bar.source_id for bar in bars],
                metadata={
                    "lookback_days": lookback,
                    "threshold": threshold,
                    "baseline_volume": round(baseline_volume, 4),
                    "latest_volume": latest.volume,
                },
            )
        )
    return sorted(events, key=lambda event: (event.occurred_at, event.ts_code))
