"""Composition root for deterministic market-signal detection."""

from __future__ import annotations

from finscope.data import DataProvider
from finscope.models import StockEvent

from .config import SignalRuleConfig
from .price import detect_price_anomalies
from .trend import detect_trend_changes
from .volume import detect_volume_anomalies


def detect_market_events(
    provider: DataProvider, config: SignalRuleConfig | None = None
) -> list[StockEvent]:
    """Run enabled rules, remove duplicate IDs, and return a stable ordering."""

    rules = config or SignalRuleConfig()
    events: list[StockEvent] = []
    if rules.volume_enabled:
        events.extend(
            detect_volume_anomalies(
                provider,
                lookback=rules.volume_lookback,
                threshold=rules.volume_threshold,
            )
        )
    if rules.price_enabled:
        events.extend(
            detect_price_anomalies(provider, threshold=rules.price_change_threshold)
        )
    if rules.trend_enabled:
        events.extend(
            detect_trend_changes(
                provider,
                short_window=rules.short_window,
                long_window=rules.long_window,
            )
        )

    unique_events = {event.event_id: event for event in events}
    return sorted(
        unique_events.values(),
        key=lambda event: (event.occurred_at, event.ts_code, event.event_type.value, event.event_id),
    )
