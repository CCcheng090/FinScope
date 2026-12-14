from datetime import datetime, timedelta

from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.research import AttentionRating, HardRiskCheck, RiskCheckStatus, RiskSnapshot
from finscope.services import scan_watchlist_from_cache
from finscope.storage import SQLiteRepository
from finscope.watchlist import WatchlistEntry


def test_verified_hard_risk_reaches_scan_and_keeps_traceable_source(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "risk-scan.sqlite3")
    now = datetime(2026, 7, 25)
    security = Security(ts_code="600519.SH", name="贵州茅台")
    market = SourceReference(source_id="market-1", source_type="market", title="日线", published_at=now)
    risk_source = SourceReference(source_id="risk-1", source_type="announcement", title="重大负面公告", published_at=now)
    repo.upsert_securities([security]); repo.upsert_sources([market, risk_source])
    repo.upsert_daily_bars([
        DailyBar(ts_code=security.ts_code, traded_at=now-timedelta(days=59-i), open=10+i/10,
                 high=10.2+i/10, low=9.9+i/10, close=10.1+i/10, volume=1000,
                 source_id=market.source_id) for i in range(60)
    ])
    repo.save_risk_snapshot(RiskSnapshot(ts_code=security.ts_code, as_of=now, checks=(
        HardRiskCheck(risk_type="major_negative_announcement", status=RiskCheckStatus.VERIFIED_PRESENT,
                      as_of=now, source_ids=(risk_source.source_id,), summary="已验证重大负面公告"),
    )))

    card = scan_watchlist_from_cache(repo, [WatchlistEntry(ts_code=security.ts_code, name=security.name)], as_of=now).scorecards[0]

    assert card.hard_risk_triggered is True
    assert card.rating is AttentionRating.STRONG_BEAR
    assert risk_source.source_id in card.source_ids
    assert repo.get_sources([risk_source.source_id])[0].title == "重大负面公告"
