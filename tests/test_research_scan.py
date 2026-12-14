from __future__ import annotations

from datetime import datetime, timedelta

from finscope.data import DailyBar, Security
from finscope.research import IndustryKind, IndustryProfile
from finscope.services import scan_watchlist_from_cache
from finscope.storage import SQLiteRepository
from finscope.watchlist import WatchlistEntry


def test_cached_scan_never_uses_demo_and_discloses_unknown_coverage(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "scan.sqlite3")
    security = Security(ts_code="000001.SZ", name="平安银行")
    repository.upsert_securities([security])
    now = datetime(2026, 7, 24)
    result = scan_watchlist_from_cache(
        repository, [WatchlistEntry(ts_code=security.ts_code, name=security.name)], as_of=now
    )

    assert len(result.scorecards) == 1
    assert result.unavailable_symbols == ()
    assert "缺少日线行情" in result.scorecards[0].data_gaps
    assert result.scorecards[0].deep_research_eligible is False


def test_scan_persists_unknown_industry_scorecard_when_cache_exists(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "scan-cache.sqlite3")
    security = Security(ts_code="000001.SZ", name="平安银行")
    now = datetime(2026, 7, 24)
    repository.upsert_securities([security])
    from finscope.models import SourceReference
    source = SourceReference(source_id="tushare-daily-1", source_type="market", title="日线", published_at=now)
    repository.upsert_sources([source])
    repository.upsert_daily_bars([
        DailyBar(ts_code=security.ts_code, traded_at=now - timedelta(days=59 - index),
                 open=10 + index / 10, high=10.2 + index / 10, low=9.9 + index / 10,
                 close=10.1 + index / 10, volume=1000, source_id=source.source_id)
        for index in range(60)
    ])

    result = scan_watchlist_from_cache(repository, [WatchlistEntry(ts_code=security.ts_code, name=security.name)], as_of=now)

    assert len(result.scorecards) == 1
    assert result.scorecards[0].industry_kind is IndustryKind.UNKNOWN
    assert "行业分类未覆盖，无法应用基本面模板" in result.scorecards[0].data_gaps
    assert result.scorecards[0].coverage_rate == 0.5
    assert repository.list_latest_scorecards() == list(result.scorecards)
