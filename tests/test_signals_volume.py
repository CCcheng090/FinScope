from pathlib import Path

import pytest

from finscope.data import DemoProvider
from finscope.models import EventType
from finscope.signals import detect_volume_anomalies


DEMO_PATH = Path(__file__).parents[1] / "data" / "demo" / "market_snapshot.json"


def test_detect_volume_anomaly_emits_traceable_stock_event() -> None:
    provider = DemoProvider.from_json(DEMO_PATH)

    events = detect_volume_anomalies(provider, lookback=5, threshold=2.0)

    assert len(events) == 1
    event = events[0]
    assert event.event_id == "volume-000001.SZ-2026-07-20"
    assert event.event_type is EventType.VOLUME_ANOMALY
    assert event.trigger_value == pytest.approx(2.5)
    assert event.source_ids == [
        "market-000001-20260713",
        "market-000001-20260714",
        "market-000001-20260715",
        "market-000001-20260716",
        "market-000001-20260717",
        "market-000001-20260720",
    ]
    assert event.metadata["baseline_volume"] == pytest.approx(100.0)
    assert event.detected_at == event.occurred_at


def test_detector_respects_threshold() -> None:
    provider = DemoProvider.from_json(DEMO_PATH)

    assert detect_volume_anomalies(provider, lookback=5, threshold=3.0) == []


@pytest.mark.parametrize(
    ("lookback", "threshold", "message"),
    [(0, 2.0, "lookback"), (5, 0.0, "threshold")],
)
def test_detector_rejects_invalid_configuration(
    lookback: int, threshold: float, message: str
) -> None:
    provider = DemoProvider.from_json(DEMO_PATH)

    with pytest.raises(ValueError, match=message):
        detect_volume_anomalies(
            provider,
            lookback=lookback,
            threshold=threshold,
        )
