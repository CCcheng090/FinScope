from pathlib import Path

import pytest

from finscope.data import DemoProvider
from finscope.models import EventType
from finscope.signals import detect_price_anomalies


DEMO_PATH = Path(__file__).parents[1] / "data" / "demo" / "market_snapshot.json"


def test_price_detector_emits_traceable_latest_daily_move() -> None:
    provider = DemoProvider.from_json(DEMO_PATH)

    events = detect_price_anomalies(provider, threshold=0.05)

    assert len(events) == 1
    event = events[0]
    assert event.event_id == "price-000001.SZ-2026-07-20"
    assert event.event_type is EventType.PRICE_ANOMALY
    assert event.trigger_value == pytest.approx(0.057143)
    assert event.source_ids == [
        "market-000001-20260717",
        "market-000001-20260720",
    ]
    assert event.metadata["direction"] == "up"


@pytest.mark.parametrize("threshold", [0, -0.01, 1.01])
def test_price_detector_rejects_invalid_threshold(threshold: float) -> None:
    provider = DemoProvider.from_json(DEMO_PATH)

    with pytest.raises(ValueError, match="threshold"):
        detect_price_anomalies(provider, threshold=threshold)
