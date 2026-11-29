from pathlib import Path

import pytest

from finscope.data import DemoProvider
from finscope.models import EventType
from finscope.signals import detect_trend_changes


DEMO_PATH = Path(__file__).parents[1] / "data" / "demo" / "market_snapshot.json"


def test_trend_detector_emits_bullish_crossover_with_full_provenance() -> None:
    provider = DemoProvider.from_json(DEMO_PATH)

    events = detect_trend_changes(provider, short_window=5, long_window=20)

    assert len(events) == 1
    event = events[0]
    assert event.event_id == "trend-000001.SZ-2026-07-20"
    assert event.event_type is EventType.TREND_CHANGE
    assert event.metadata["direction"] == "bullish"
    assert event.metadata["previous_short_ma"] < event.metadata["previous_long_ma"]
    assert event.metadata["current_short_ma"] > event.metadata["current_long_ma"]
    assert len(event.source_ids) == 21
    assert event.source_ids[0] == "market-000001-20260622"
    assert event.source_ids[-1] == "market-000001-20260720"


@pytest.mark.parametrize(
    ("short_window", "long_window"), [(0, 20), (5, 1), (20, 20), (21, 20)]
)
def test_trend_detector_rejects_invalid_windows(
    short_window: int, long_window: int
) -> None:
    provider = DemoProvider.from_json(DEMO_PATH)

    with pytest.raises(ValueError):
        detect_trend_changes(
            provider, short_window=short_window, long_window=long_window
        )
