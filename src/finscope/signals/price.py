"""Deterministic daily price-move detection."""

from __future__ import annotations

from finscope.data import DataProvider
from finscope.models import EventType, StockEvent


def detect_price_anomalies(
    provider: DataProvider, *, threshold: float = 0.05
) -> list[StockEvent]:
    """Return events when the latest close moves beyond ``threshold``.

    The comparison uses two consecutive closes only, which makes the event
    reproducible for cached as well as live daily-bar providers.
    """

    if not 0 < threshold <= 1:
        raise ValueError("threshold must be greater than 0 and at most 1")

    events: list[StockEvent] = []
    for security in provider.list_securities():
        bars = provider.get_daily_bars(security.ts_code, limit=2)
        if len(bars) < 2:
            continue

        previous, latest = bars
        if previous.close <= 0:
            continue
        change_ratio = (latest.close - previous.close) / previous.close
        if abs(change_ratio) < threshold:
            continue

        direction = "up" if change_ratio > 0 else "down"
        event_day = latest.traded_at.date().isoformat()
        events.append(
            StockEvent(
                event_id=f"price-{security.ts_code}-{event_day}",
                ts_code=security.ts_code,
                name=security.name,
                event_type=EventType.PRICE_ANOMALY,
                occurred_at=latest.traded_at,
                detected_at=latest.traded_at,
                trigger_reason=(
                    f"Latest close moved {direction} by {abs(change_ratio):.2%} "
                    "from the previous trading day"
                ),
                trigger_value=round(change_ratio, 6),
                source_ids=[previous.source_id, latest.source_id],
                metadata={
                    "threshold": threshold,
                    "previous_close": previous.close,
                    "latest_close": latest.close,
                    "direction": direction,
                },
            )
        )
    return sorted(events, key=lambda event: (event.occurred_at, event.ts_code))
