from pathlib import Path

from finscope.data import DemoProvider
from finscope.signals import SignalRuleConfig, detect_market_events


DEMO_PATH = Path(__file__).parents[1] / "data" / "demo" / "market_snapshot.json"


def test_market_engine_runs_enabled_rules_in_deterministic_order() -> None:
    provider = DemoProvider.from_json(DEMO_PATH)

    events = detect_market_events(provider)

    assert [event.event_id for event in events] == [
        "price-000001.SZ-2026-07-20",
        "trend-000001.SZ-2026-07-20",
        "volume-000001.SZ-2026-07-20",
    ]
    assert len({event.event_id for event in events}) == len(events)


def test_market_engine_respects_rule_toggles() -> None:
    provider = DemoProvider.from_json(DEMO_PATH)
    config = SignalRuleConfig(volume_enabled=False, trend_enabled=False)

    events = detect_market_events(provider, config)

    assert [event.event_id for event in events] == ["price-000001.SZ-2026-07-20"]
