from pathlib import Path

import pytest

from finscope.data import DataProvider, DemoProvider


DEMO_PATH = Path(__file__).parents[1] / "data" / "demo" / "market_snapshot.json"


def test_demo_provider_loads_validated_snapshot() -> None:
    provider = DemoProvider.from_json(DEMO_PATH)

    assert isinstance(provider, DataProvider)
    assert [item.ts_code for item in provider.list_securities()] == [
        "000001.SZ",
        "600519.SH",
    ]
    bars = provider.get_daily_bars("000001.SZ", limit=2)
    assert [bar.traded_at.day for bar in bars] == [17, 20]
    assert bars[-1].source_id == "market-000001-20260720"


def test_demo_provider_resolves_sources_in_requested_order() -> None:
    provider = DemoProvider.from_json(DEMO_PATH)

    source_ids = ["market-600519-20260720", "market-000001-20260720"]
    sources = provider.get_sources(source_ids)

    assert [source.source_id for source in sources] == source_ids
    assert "收盘" in sources[0].excerpt


def test_demo_provider_rejects_unknown_security_and_invalid_limit() -> None:
    provider = DemoProvider.from_json(DEMO_PATH)

    with pytest.raises(KeyError, match="unknown security"):
        provider.get_daily_bars("000002.SZ")
    with pytest.raises(ValueError, match="positive integer"):
        provider.get_daily_bars("000001.SZ", limit=0)
