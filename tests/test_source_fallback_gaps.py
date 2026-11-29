from __future__ import annotations

from datetime import datetime, timedelta

from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.research import FactAvailability, FactDomain, SourceStatus
from finscope.services.research_scan import scan_watchlist_from_cache
from finscope.storage import SQLiteRepository
from finscope.watchlist import WatchlistEntry


def test_successful_fallback_domain_does_not_leave_the_failed_primary_as_a_scorecard_gap(tmp_path) -> None:
    now = datetime(2026, 7, 26)
    code = "002156.SZ"
    repository = SQLiteRepository(tmp_path / "fallback-gap.sqlite3")
    repository.upsert_securities([Security(ts_code=code, name="通富微电")])
    repository.upsert_watchlist_entry(WatchlistEntry(ts_code=code, name="通富微电"))
    source = SourceReference(source_id="market", source_type="market", title="日线", published_at=now)
    repository.upsert_sources([source])
    repository.upsert_daily_bars([
        DailyBar(ts_code=code, traded_at=now - timedelta(days=59 - offset), open=10, high=11, low=9, close=10 + offset / 100, volume=1_000, source_id="market")
        for offset in range(60)
    ])
    repository.save_source_status(SourceStatus(
        ts_code=code, domain=FactDomain.INDUSTRY, provider="AKShare", endpoint="profile",
        availability=FactAvailability.UNAVAILABLE, checked_at=now, error_code="request_failed",
    ))
    repository.save_source_status(SourceStatus(
        ts_code=code, domain=FactDomain.INDUSTRY, provider="Tushare", endpoint="stock_basic",
        availability=FactAvailability.AVAILABLE, checked_at=now, as_of=now, source_ids=("market",),
    ))

    card = scan_watchlist_from_cache(repository, repository.list_watchlist_entries(enabled_only=True), as_of=now).scorecards[0]

    assert not any(gap.startswith("industry/") for gap in card.data_gaps)
