from pathlib import Path

from finscope.data import DemoProvider
from finscope.services import run_provider_pipeline
from finscope.signals import SignalRuleConfig
from finscope.storage import SQLiteRepository
from finscope.watchlist import WatchlistEntry


DEMO_PATH = Path(__file__).parents[1] / "data" / "demo" / "market_snapshot.json"


def test_persisted_watchlist_and_rules_control_current_events(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    active = WatchlistEntry(ts_code="000001.SZ", name="平安银行")
    inactive = WatchlistEntry(ts_code="600519.SH", name="贵州茅台")
    repository.upsert_watchlist_entry(active)
    repository.upsert_watchlist_entry(inactive)
    provider = DemoProvider.from_json(DEMO_PATH)

    rules = SignalRuleConfig()
    repository.save_signal_rule_config(rules)
    enabled_codes = {
        item.ts_code for item in repository.list_watchlist_entries(enabled_only=True)
    }
    current = run_provider_pipeline(
        provider, config=repository.load_signal_rule_config(), enabled_codes=enabled_codes
    )

    assert len(current.briefs) == 3
    assert {brief.event.ts_code for brief in current.briefs} == {"000001.SZ"}
    repository.upsert_signal_events([brief.event for brief in current.briefs])
    assert len(repository.list_signal_events()) == 3

    repository.set_watchlist_enabled(active.ts_code, enabled=False)
    enabled_codes = {
        item.ts_code for item in repository.list_watchlist_entries(enabled_only=True)
    }
    paused = run_provider_pipeline(provider, config=rules, enabled_codes=enabled_codes)
    assert paused.briefs == ()

    disabled_rules = SignalRuleConfig(
        volume_enabled=False, price_enabled=False, trend_enabled=False
    )
    repository.save_signal_rule_config(disabled_rules)
    assert repository.load_signal_rule_config() == disabled_rules
    assert run_provider_pipeline(
        provider, config=disabled_rules, enabled_codes={active.ts_code}
    ).briefs == ()
