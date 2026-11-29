from datetime import datetime

import pytest

from finscope.models import EventType, StockEvent
from finscope.signals import SignalRuleConfig
from finscope.storage import SQLiteRepository


def _event(**changes: object) -> StockEvent:
    base = StockEvent(
        event_id="volume_anomaly-000001.SZ-20260720",
        ts_code="000001.SZ",
        name="平安银行",
        event_type=EventType.VOLUME_ANOMALY,
        occurred_at=datetime(2026, 7, 20, 15, 0),
        detected_at=datetime(2026, 7, 20, 15, 5),
        trigger_reason="成交量是近5日均值的2.4倍",
        trigger_value=2.4,
        source_ids=["market-000001-20260720"],
        metadata={"lookback_days": 5, "threshold": 2.0},
    )
    return base.model_copy(update=changes)


def test_signal_events_are_idempotent_and_keep_latest_payload(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    original = _event()
    updated = _event(trigger_value=2.8, metadata={"lookback_days": 10})

    assert repository.upsert_signal_events([original]) == 1
    assert repository.upsert_signal_events([updated]) == 1

    events = repository.list_signal_events()
    assert len(events) == 1
    assert events[0].event_id == original.event_id
    assert events[0].trigger_value == 2.8
    assert events[0].metadata == {"lookback_days": 10}


def test_signal_event_history_can_exclude_legacy_or_demo_rows(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    repository.upsert_signal_events([_event()], origin="cache")
    legacy = _event(event_id="legacy-000001.SZ-20260720")
    repository.upsert_signal_events([legacy], origin="legacy")

    assert repository.list_signal_events(origin="cache") == [_event()]
    assert repository.list_signal_events(origin="legacy") == [legacy]
    with pytest.raises(ValueError, match="origin"):
        repository.list_signal_events(origin="unknown")


def test_signal_events_can_be_filtered_and_read_newest_first(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    older = _event()
    newer = _event(
        event_id="price_anomaly-600519.SH-20260721",
        ts_code="600519.SH",
        name="贵州茅台",
        event_type=EventType.PRICE_ANOMALY,
        occurred_at=datetime(2026, 7, 21, 15, 0),
    )
    repository.upsert_signal_events([older, newer])

    assert [item.event_id for item in repository.list_signal_events()] == [newer.event_id, older.event_id]
    assert repository.list_signal_events(ts_code="000001.SZ") == [older]
    assert repository.list_signal_events(limit=1) == [newer]
    assert repository.get_signal_event(older.event_id) == older
    with pytest.raises(ValueError, match="positive integer"):
        repository.list_signal_events(limit=0)
    with pytest.raises(KeyError, match="unknown signal event"):
        repository.get_signal_event("not-found")


def test_signal_rule_config_survives_repository_reopen(tmp_path) -> None:
    database_path = tmp_path / "cache.sqlite3"
    repository = SQLiteRepository(database_path)
    config = SignalRuleConfig(
        volume_threshold=2.5,
        price_change_threshold=0.08,
        short_window=3,
        long_window=10,
    )
    repository.save_signal_rule_config(config)

    reopened = SQLiteRepository(database_path)
    assert reopened.load_signal_rule_config() == config
