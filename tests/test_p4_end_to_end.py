"""P4 cache-only integration contracts across runner, storage, and UI helpers."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.research import AttentionRating, HardRiskFlag, IndustryKind, ResearchScorecard, ResearchStyle
from finscope.services.research_scan import scan_watchlist_from_cache
from finscope.services.scheduled_scan import (
    ALREADY_CLAIMED,
    CACHE_STALE,
    WATCHLIST_CACHE_SCOPE,
    run_scheduled_cache_scan,
)
from finscope.storage import SQLiteRepository
from finscope.watchlist import WatchlistEntry


NOW = datetime(2026, 7, 25, 18, 0)
SECURITY = Security(ts_code="600519.SH", name="贵州茅台")
SOURCE_ID = "p4-cache-source"


def _repository(path, *, latest_at: datetime = NOW) -> SQLiteRepository:
    repository = SQLiteRepository(path)
    repository.upsert_securities([SECURITY])
    repository.upsert_watchlist_entry(WatchlistEntry(ts_code=SECURITY.ts_code, name=SECURITY.name))
    repository.upsert_sources([
        SourceReference(source_id=SOURCE_ID, source_type="market", title="P4 本地缓存", published_at=latest_at),
    ])
    repository.upsert_daily_bars([
        DailyBar(
            ts_code=SECURITY.ts_code, traded_at=latest_at - timedelta(days=59 - index),
            open=100 + index, high=101 + index, low=99 + index, close=100.5 + index,
            volume=1_000, source_id=SOURCE_ID,
        )
        for index in range(60)
    ])
    return repository


def _card(*, rating: AttentionRating, score: float, eligible: bool, hard: bool = False) -> ResearchScorecard:
    return ResearchScorecard(
        ts_code=SECURITY.ts_code, as_of=NOW, style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.UNKNOWN, score=score, rating=rating, coverage_rate=0.2,
        factor_scores={"fundamental": None, "valuation": None, "technical": score, "event": None},
        hard_risk_triggered=hard,
        hard_risk_flags=(HardRiskFlag(code="st_delisting", label="ST", source_id=SOURCE_ID),) if hard else (),
        source_ids=(SOURCE_ID,), policy_version="attention-v2", deep_research_eligible=eligible,
    )


@pytest.mark.parametrize(
    ("category", "previous", "current"),
    [
        ("hard_risk", None, _card(rating=AttentionRating.AVOID, score=0, eligible=False, hard=True)),
        ("new_candidate", None, _card(rating=AttentionRating.MODERATE, score=65, eligible=True)),
        (
            "rating_change", _card(rating=AttentionRating.WATCH, score=50, eligible=False),
            _card(rating=AttentionRating.MODERATE, score=65, eligible=False),
        ),
    ],
)
def test_all_scan_notification_categories_are_deduped_after_scorecard_persistence(
    tmp_path, monkeypatch, category, previous, current,
) -> None:
    """Each meaningful state creates one durable, date-scoped notification at most."""

    repository = _repository(tmp_path / f"{category}.sqlite3")
    if previous is not None:
        repository.save_scorecards([previous.model_copy(update={"as_of": NOW - timedelta(days=1)})])
    monkeypatch.setattr("finscope.services.research_scan.build_scorecard", lambda **_kwargs: current)
    entries = repository.list_watchlist_entries(enabled_only=True)

    first = scan_watchlist_from_cache(
        repository, entries, as_of=NOW, notification_scope=WATCHLIST_CACHE_SCOPE,
        notification_trading_date="2026-07-25",
    )
    second = scan_watchlist_from_cache(
        repository, entries, as_of=NOW, notification_scope=WATCHLIST_CACHE_SCOPE,
        notification_trading_date="2026-07-25",
    )

    notifications = repository.list_notifications()
    assert first.notifications_created == 1
    assert second.notifications_created == 0
    assert [item.category for item in notifications] == [category]
    assert repository.list_latest_scorecards()[0].rating == current.rating


def test_runner_duplicate_and_stale_outcomes_remain_durable_after_reopen(tmp_path) -> None:
    """Cache preflight, daily fencing, and persisted status require no external services."""

    path = tmp_path / "runner.sqlite3"
    repository = _repository(path)
    first = run_scheduled_cache_scan(repository, as_of=NOW)
    duplicate = run_scheduled_cache_scan(repository, as_of=NOW + timedelta(minutes=1))

    assert first.status == "succeeded"
    assert duplicate.status == "skipped"
    assert duplicate.error_code == ALREADY_CLAIMED
    reopened = SQLiteRepository(path)
    persisted = reopened.get_scheduled_scan_run_for_key(
        scope=WATCHLIST_CACHE_SCOPE, style="balanced", trading_date="2026-07-25",
    )
    assert persisted is not None and persisted.status == "succeeded"

    stale = _repository(tmp_path / "stale.sqlite3", latest_at=NOW - timedelta(days=11))
    stale_outcome = run_scheduled_cache_scan(stale, as_of=NOW)
    assert stale_outcome.status == "skipped"
    assert stale_outcome.error_code == CACHE_STALE


def test_explicit_failed_retry_is_fenced_but_never_restarts_a_succeeded_job(tmp_path, monkeypatch) -> None:
    """Manual retry is authorized only for a failed same-day cache job."""

    repository = _repository(tmp_path / "failed-retry.sqlite3")

    def fail_once(*_args, **_kwargs):
        raise RuntimeError("test failure")

    monkeypatch.setattr("finscope.services.scheduled_scan.scan_watchlist_from_cache", fail_once)
    failed = run_scheduled_cache_scan(repository, as_of=NOW)
    assert failed.status == "failed"

    from finscope.services.research_scan import ScanResult

    monkeypatch.setattr(
        "finscope.services.scheduled_scan.scan_watchlist_from_cache",
        lambda *_args, **_kwargs: ScanResult(scorecards=(), unavailable_symbols=(), notifications_created=0),
    )
    retried = run_scheduled_cache_scan(repository, as_of=NOW + timedelta(minutes=1), retry_failed=True)
    terminal = run_scheduled_cache_scan(repository, as_of=NOW + timedelta(minutes=2), retry_failed=True)

    assert retried.status == "succeeded"
    assert retried.run is not None and failed.run is not None
    assert retried.run.run_id != failed.run.run_id
    assert retried.run.attempt_count == 2
    assert terminal.status == "skipped"
    assert terminal.error_code == ALREADY_CLAIMED


def test_notification_read_state_persists_across_reopen_and_repeat_actions_are_idempotent(tmp_path) -> None:
    """A read acknowledgement is durable, so reopening never resurrects a reminder."""

    path = tmp_path / "notification-read.sqlite3"
    repository = SQLiteRepository(path)
    created = repository.add_notification(
        ts_code=SECURITY.ts_code, category="candidate", title="候选", body="body",
        dedupe_key="e2e:read-persistence",
    )

    assert repository.mark_notification_read(created.notification_id) is True
    reopened = SQLiteRepository(path)
    assert reopened.list_notifications(unread_only=True) == []
    assert reopened.mark_notification_read(created.notification_id) is False
    assert reopened.mark_all_notifications_read() == 0
