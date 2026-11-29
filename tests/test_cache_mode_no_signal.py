from pathlib import Path

from finscope.data import DemoProvider
from finscope.services import run_provider_pipeline
from finscope.signals import SignalRuleConfig
from finscope.storage import SQLiteRepository


DEMO_PATH = Path(__file__).parents[1] / "data" / "demo" / "market_snapshot.json"


def test_cached_market_data_can_validly_produce_no_events(tmp_path) -> None:
    """No current signal is not a reason to replace real cached data with demo data."""

    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    provider = DemoProvider.from_json(DEMO_PATH)
    securities = provider.list_securities()
    bars = [bar for item in securities for bar in provider.get_daily_bars(item.ts_code)]
    source_ids = [bar.source_id for bar in bars]
    repository.upsert_securities(securities)
    repository.upsert_sources(provider.get_sources(source_ids))
    repository.upsert_daily_bars(bars)

    result = run_provider_pipeline(
        repository,
        config=SignalRuleConfig(
            volume_enabled=False, price_enabled=False, trend_enabled=False
        ),
        enabled_codes={item.ts_code for item in securities},
    )

    assert repository.count_daily_bars() > 0
    assert result.briefs == ()
