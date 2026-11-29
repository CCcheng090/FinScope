"""Regression contracts for atomic deterministic scan persistence."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.research import AttentionRating, HardRiskFlag, IndustryKind, ResearchScorecard, ResearchStyle
from finscope.services.scheduled_scan import WATCHLIST_CACHE_SCOPE, run_scheduled_cache_scan
from finscope.storage import Notification, SQLiteRepository
from finscope.watchlist import WatchlistEntry


NOW = datetime(2026, 7, 25, 18, 0)
SECURITY = Security(ts_code="600519.SH", name="贵州茅台")
SOURCE_ID = "atomic-cache-source"


def _repository(path) -> SQLiteRepository:
    repository = SQLiteRepository(path)
    repository.upsert_securities([SECURITY])
    repository.upsert_watchlist_entry(WatchlistEntry(ts_code=SECURITY.ts_code, name=SECURITY.name))
    repository.upsert_sources([
        SourceReference(source_id=SOURCE_ID, source_type="market", title="本地行情", published_at=NOW),
    ])
    repository.upsert_daily_bars([
        DailyBar(
            ts_code=SECURITY.ts_code, traded_at=NOW - timedelta(days=59 - index),
            open=100 + index, high=101 + index, low=99 + index, close=100.5 + index,
            volume=1_000, source_id=SOURCE_ID,
        )
        for index in range(60)
    ])
    return repository


def _card(*, rating: AttentionRating, eligible: bool, hard: bool = False) -> ResearchScorecard:
    return ResearchScorecard(
        ts_code=SECURITY.ts_code, as_of=NOW, style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.UNKNOWN, score=65 if eligible else 0,
        rating=rating, coverage_rate=0.2,
        factor_scores={"fundamental": None, "valuation": None, "technical": 65, "event": None},
        hard_risk_triggered=hard,
        hard_risk_flags=(HardRiskFlag(code="st_delisting", label="ST", source_id=SOURCE_ID),) if hard else (),
        source_ids=(SOURCE_ID,), policy_version="attention-v2", deep_research_eligible=eligible,
    )


def test_atomic_scorecard_notification_write_rolls_back_both_on_notification_failure(tmp_path, monkeypatch) -> None:
    """No scorecard can survive a failed notification insert in the same unit of work."""

    repository = _repository(tmp_path / "atomic.sqlite3")
    card = _card(rating=AttentionRating.MODERATE, eligible=True)
    notice = Notification(
        notification_id="n-1", ts_code=SECURITY.ts_code, category="new_candidate",
        title="候选", body="body", created_at=NOW, dedupe_key="atomic:new-candidate",
    )

    def fail_insert(*_args, **_kwargs):
        raise sqlite3.OperationalError("injected notification failure")

    import sqlite3

    monkeypatch.setattr(repository, "_insert_notification", fail_insert, raising=False)
    with pytest.raises(sqlite3.OperationalError, match="injected notification failure"):
        repository.save_scorecards_and_notifications([card], [notice])

    assert repository.list_latest_scorecards() == []
    assert repository.list_notifications() == []


@pytest.mark.parametrize(
    ("category", "previous", "current"),
    [
        ("hard_risk", None, _card(rating=AttentionRating.AVOID, eligible=False, hard=True)),
        ("new_candidate", None, _card(rating=AttentionRating.MODERATE, eligible=True)),
        ("rating_change", _card(rating=AttentionRating.WATCH, eligible=False), _card(rating=AttentionRating.MODERATE, eligible=False)),
    ],
)
def test_failed_scheduled_scan_retry_reconstructs_original_notification_once(
    tmp_path, monkeypatch, category, previous, current,
) -> None:
    """A failed atomic scan leaves prior state intact so its retry emits the original intent once."""

    repository = _repository(tmp_path / f"retry-{category}.sqlite3")
    if previous is not None:
        repository.save_scorecards([previous.model_copy(update={"as_of": NOW - timedelta(days=1)})])
    monkeypatch.setattr("finscope.services.research_scan.build_scorecard", lambda **_kwargs: current)

    original_insert = getattr(repository, "_insert_notification", None)
    calls = 0

    def fail_once(connection, notification):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("injected first notification failure")
        return original_insert(connection, notification)

    monkeypatch.setattr(repository, "_insert_notification", fail_once, raising=False)
    failed = run_scheduled_cache_scan(repository, as_of=NOW)
    assert failed.status == "failed"
    persisted = repository.list_latest_scorecards()
    assert [item.rating for item in persisted] == ([] if previous is None else [previous.rating])
    assert repository.list_notifications() == []

    retried = run_scheduled_cache_scan(repository, as_of=NOW + timedelta(minutes=1), retry_failed=True)
    retried_again = run_scheduled_cache_scan(repository, as_of=NOW + timedelta(minutes=2), retry_failed=True)
    notifications = repository.list_notifications()

    assert retried.status == "succeeded"
    assert retried.scan_result is not None and retried.scan_result.notifications_created == 1
    assert retried_again.status == "skipped"
    assert [item.category for item in notifications] == [category]
    assert repository.list_latest_scorecards()[0].rating == current.rating


def test_atomic_scorecard_notification_write_preserves_notification_dedupe(tmp_path) -> None:
    """The atomic API reports only a newly inserted notification, including duplicate retries."""

    repository = _repository(tmp_path / "dedupe.sqlite3")
    card = _card(rating=AttentionRating.MODERATE, eligible=True)
    notice = Notification(
        notification_id="n-1", ts_code=SECURITY.ts_code, category="new_candidate",
        title="候选", body="body", created_at=NOW, dedupe_key="atomic:dedupe",
    )

    assert repository.save_scorecards_and_notifications([card], [notice]) == 1
    assert repository.save_scorecards_and_notifications([card], [notice]) == 0
    assert len(repository.list_notifications()) == 1
