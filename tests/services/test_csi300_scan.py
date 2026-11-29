from datetime import datetime, timedelta
import sqlite3

from finscope.data import DailyBar, Security
from finscope.data.models import Csi300Constituent
from finscope.models import SourceReference
from finscope.services.csi300_scan import scan_csi300_from_cache
from finscope.storage import SQLiteRepository


NOW = datetime(2026, 7, 27, 18, 0)


def _directory(repository: SQLiteRepository) -> None:
    source = SourceReference(source_id="csi300-source", source_type="market", title="沪深300目录", published_at=NOW)
    members = [
        Csi300Constituent(
            ts_code=f"{index:06d}.SZ" if index < 300 else "600000.SH",
            name=f"成分股{index}", as_of=NOW, source_id=source.source_id,
        )
        for index in range(1, 300)
    ]
    members.append(Csi300Constituent(ts_code="600000.SH", name="浦发银行", as_of=NOW, source_id=source.source_id))
    repository.replace_csi300_constituents(members, source=source, synced_at=NOW)


def test_csi300_scan_scores_only_fresh_member_cache_without_notifications(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "csi300-scan.sqlite3")
    _directory(repository)
    source = SourceReference(source_id="daily-source", source_type="market", title="真实日线", published_at=NOW)
    repository.upsert_sources([source])
    repository.upsert_securities([Security(ts_code="600000.SH", name="浦发银行")])
    repository.upsert_daily_bars([
        DailyBar(
            ts_code="600000.SH", traded_at=NOW - timedelta(days=59 - index),
            open=10 + index, high=11 + index, low=9 + index, close=10.5 + index,
            volume=1000, source_id=source.source_id,
        )
        for index in range(60)
    ])

    outcome = scan_csi300_from_cache(repository, as_of=NOW, cache_max_age_days=10)

    assert outcome.status == "succeeded"
    assert outcome.member_count == 300
    assert outcome.cached_count == 1
    assert outcome.missing_or_stale_count == 299
    assert len(outcome.scan_result.scorecards) == 1
    assert outcome.scan_result.scorecards[0].ts_code == "600000.SH"
    assert outcome.scan_result.notifications_created == 0


def test_csi300_scan_is_unavailable_without_a_verified_directory(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "csi300-missing.sqlite3")

    outcome = scan_csi300_from_cache(repository, as_of=NOW)

    assert outcome.status == "unavailable"
    assert outcome.error_code == "csi300_directory_missing"
    assert outcome.member_count == 0


def test_csi300_scan_rejects_an_incomplete_persisted_directory(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "csi300-incomplete.sqlite3")
    _directory(repository)
    with sqlite3.connect(repository.database_path) as connection:
        connection.execute("DELETE FROM csi300_constituents WHERE ts_code <> '600000.SH'")

    outcome = scan_csi300_from_cache(repository, as_of=NOW)

    assert outcome.status == "unavailable"
    assert outcome.error_code == "csi300_directory_incomplete"
    assert outcome.member_count == 1
