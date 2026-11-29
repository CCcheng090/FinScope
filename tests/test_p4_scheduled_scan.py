from __future__ import annotations

from datetime import datetime, timedelta
import subprocess
import sys

import pytest

from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.services.scheduled_scan import (
    CACHE_MISSING,
    CACHE_STALE,
    SCAN_FAILED,
    WATCHLIST_CACHE_SCOPE,
    WATCHLIST_CACHE_MANUAL_SCOPE,
    recalculate_watchlist_from_cache,
    run_scheduled_cache_scan,
)
from finscope.storage import SQLiteRepository
from finscope.watchlist import WatchlistEntry


NOW = datetime(2026, 7, 25, 18, 0)
SECURITY = Security(ts_code="600519.SH", name="贵州茅台")


def _ready_repository(path, *, latest_at: datetime = NOW) -> SQLiteRepository:
    repository = SQLiteRepository(path)
    repository.upsert_securities([SECURITY])
    repository.upsert_watchlist_entry(WatchlistEntry(ts_code=SECURITY.ts_code, name=SECURITY.name))
    source = SourceReference(
        source_id="market-cache", source_type="market", title="日线缓存", published_at=latest_at,
    )
    repository.upsert_sources([source])
    repository.upsert_daily_bars([
        DailyBar(
            ts_code=SECURITY.ts_code,
            traded_at=latest_at - timedelta(days=59 - index),
            open=100 + index, high=101 + index, low=99 + index,
            close=100.5 + index, volume=1_000, source_id=source.source_id,
        )
        for index in range(60)
    ])
    return repository


def test_runner_skips_missing_cache_without_calling_cache_scanner(tmp_path, monkeypatch) -> None:
    repository = SQLiteRepository(tmp_path / "missing.sqlite3")
    repository.upsert_securities([SECURITY])
    repository.upsert_watchlist_entry(WatchlistEntry(ts_code=SECURITY.ts_code, name=SECURITY.name))
    monkeypatch.setattr(
        "finscope.services.scheduled_scan.scan_watchlist_from_cache",
        lambda *_args, **_kwargs: pytest.fail("cache scanner must not run when cache is missing"),
    )

    outcome = run_scheduled_cache_scan(repository, as_of=NOW)

    assert outcome.status == "skipped"
    assert outcome.error_code == CACHE_MISSING
    assert outcome.run.scope == WATCHLIST_CACHE_SCOPE
    assert outcome.run.scanned_count == 0


def test_runner_skips_stale_cache_without_scoring_old_bars(tmp_path, monkeypatch) -> None:
    repository = _ready_repository(tmp_path / "stale.sqlite3", latest_at=NOW - timedelta(days=11))
    monkeypatch.setattr(
        "finscope.services.scheduled_scan.scan_watchlist_from_cache",
        lambda *_args, **_kwargs: pytest.fail("stale cached bars must never be scored"),
    )

    outcome = run_scheduled_cache_scan(repository, as_of=NOW)

    assert outcome.status == "skipped"
    assert outcome.error_code == CACHE_STALE


def test_runner_records_scanner_failure_and_explicit_retry_uses_new_fenced_run(tmp_path, monkeypatch) -> None:
    repository = _ready_repository(tmp_path / "retry.sqlite3")

    def failing_scanner(*_args, **_kwargs):
        raise RuntimeError("provider or API key must not leak into ledger")

    monkeypatch.setattr("finscope.services.scheduled_scan.scan_watchlist_from_cache", failing_scanner)
    failed = run_scheduled_cache_scan(repository, as_of=NOW)
    assert failed.status == "failed"
    assert failed.error_code == SCAN_FAILED

    calls: list[tuple[object, object]] = []
    from finscope.services.research_scan import ScanResult

    def succeeding_scanner(_repository, entries, **_kwargs):
        calls.append((_repository, entries))
        return ScanResult(scorecards=(), unavailable_symbols=(), notifications_created=0)

    monkeypatch.setattr("finscope.services.scheduled_scan.scan_watchlist_from_cache", succeeding_scanner)
    retried = run_scheduled_cache_scan(repository, as_of=NOW + timedelta(minutes=1), retry_failed=True)
    assert retried.status == "succeeded"
    assert retried.run.run_id != failed.run.run_id
    assert retried.run.attempt_count == 2
    assert len(calls) == 1


def test_runner_recovers_only_a_stale_running_lease_with_an_explicit_bound(tmp_path) -> None:
    """A crashed worker can be reclaimed after its lease, but a fresh one remains fenced."""

    repository = _ready_repository(tmp_path / "stale-lease.sqlite3")
    claimed = repository.claim_scheduled_scan(
        scope=WATCHLIST_CACHE_SCOPE, style="balanced", trading_date="2026-07-25", now=NOW,
    )
    assert claimed is not None and claimed.status == "running"

    fresh = run_scheduled_cache_scan(
        repository, as_of=NOW + timedelta(minutes=4), stale_lease_after=timedelta(minutes=5),
    )
    recovered = run_scheduled_cache_scan(
        repository, as_of=NOW + timedelta(minutes=6), stale_lease_after=timedelta(minutes=5),
    )

    assert fresh.status == "skipped"
    assert fresh.run is not None and fresh.run.run_id == claimed.run_id
    assert recovered.status == "succeeded"
    assert recovered.run is not None and recovered.run.run_id != claimed.run_id
    assert recovered.run.attempt_count == 2


def test_runner_marks_preflight_exception_as_failed_instead_of_leaving_a_running_claim(tmp_path, monkeypatch) -> None:
    repository = _ready_repository(tmp_path / "preflight-error.sqlite3")
    monkeypatch.setattr(repository, "list_watchlist_entries", lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("db detail")))

    outcome = run_scheduled_cache_scan(repository, as_of=NOW)

    assert outcome.status == "failed"
    assert outcome.error_code == SCAN_FAILED
    assert outcome.run is not None and outcome.run.status == "failed"


def test_runner_only_passes_enabled_watchlist_entries_and_never_uses_providers_or_llm(tmp_path, monkeypatch) -> None:
    repository = _ready_repository(tmp_path / "enabled.sqlite3")
    repository.upsert_watchlist_entry(WatchlistEntry(ts_code="000001.SZ", name="平安银行", enabled=False))
    seen: dict[str, object] = {}
    from finscope.services.research_scan import ScanResult

    def scanner(_repository, entries, **kwargs):
        seen["entries"] = entries
        seen["kwargs"] = kwargs
        return ScanResult(scorecards=(), unavailable_symbols=(), notifications_created=0)

    monkeypatch.setattr("finscope.services.scheduled_scan.scan_watchlist_from_cache", scanner)
    from finscope.data.akshare import AKShareProvider
    from finscope.data.tushare import TushareProvider
    import openai

    monkeypatch.setattr(AKShareProvider, "get_daily_bars", lambda *_args, **_kwargs: pytest.fail("provider call"))
    monkeypatch.setattr(TushareProvider, "get_daily_bars", lambda *_args, **_kwargs: pytest.fail("provider call"))
    monkeypatch.setattr(openai, "OpenAI", lambda *_args, **_kwargs: pytest.fail("LLM call"))
    outcome = run_scheduled_cache_scan(repository, as_of=NOW)

    assert outcome.status == "succeeded"
    assert [entry.ts_code for entry in seen["entries"]] == [SECURITY.ts_code]
    assert outcome.run.scope == WATCHLIST_CACHE_SCOPE


def test_manual_scope_has_an_independent_same_day_ledger_and_notification_namespace(tmp_path, monkeypatch) -> None:
    repository = _ready_repository(tmp_path / "manual-scope.sqlite3")
    from finscope.services.research_scan import ScanResult

    seen_scopes: list[str] = []

    def scanner(_repository, _entries, **kwargs):
        seen_scopes.append(kwargs["notification_scope"])
        return ScanResult(scorecards=(), unavailable_symbols=(), notifications_created=0)

    monkeypatch.setattr("finscope.services.scheduled_scan.scan_watchlist_from_cache", scanner)
    scheduled = run_scheduled_cache_scan(repository, as_of=NOW)
    manual = run_scheduled_cache_scan(
        repository, as_of=NOW, scope=WATCHLIST_CACHE_MANUAL_SCOPE,
    )

    assert scheduled.status == manual.status == "succeeded"
    assert scheduled.run is not None and scheduled.run.scope == WATCHLIST_CACHE_SCOPE
    assert manual.run is not None and manual.run.scope == WATCHLIST_CACHE_MANUAL_SCOPE
    assert seen_scopes == [WATCHLIST_CACHE_SCOPE, WATCHLIST_CACHE_MANUAL_SCOPE]


def test_cache_recalculation_is_available_after_a_same_day_scan_without_notifications(tmp_path, monkeypatch) -> None:
    """New SQLite facts must be scoreable without breaking the daily scan ledger."""

    repository = _ready_repository(tmp_path / "recalculate.sqlite3")
    original = run_scheduled_cache_scan(
        repository, as_of=NOW, scope=WATCHLIST_CACHE_MANUAL_SCOPE,
    )
    assert original.status == "succeeded"
    seen: dict[str, object] = {}
    from finscope.services.research_scan import ScanResult

    def scanner(_repository, entries, **kwargs):
        seen["entries"] = entries
        seen.update(kwargs)
        return ScanResult(scorecards=(), unavailable_symbols=(), notifications_created=0)

    monkeypatch.setattr("finscope.services.scheduled_scan.scan_watchlist_from_cache", scanner)
    outcome = recalculate_watchlist_from_cache(repository, as_of=NOW + timedelta(minutes=1))

    assert outcome.status == "succeeded"
    assert outcome.error_code is None
    assert outcome.run is None
    assert seen["emit_notifications"] is False
    assert [item.ts_code for item in seen["entries"]] == [SECURITY.ts_code]


def test_cached_hard_risk_notification_is_date_scoped_and_counted_only_when_created(tmp_path, monkeypatch) -> None:
    repository = _ready_repository(tmp_path / "dedupe.sqlite3")
    from finscope.research import AttentionRating, HardRiskFlag, IndustryKind, ResearchScorecard, ResearchStyle
    from finscope.services.research_scan import scan_watchlist_from_cache

    card = ResearchScorecard(
        ts_code=SECURITY.ts_code, as_of=NOW, style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.UNKNOWN, score=0, rating=AttentionRating.AVOID,
        coverage_rate=0, factor_scores={"fundamental": None, "valuation": None, "technical": None, "event": None},
        hard_risk_triggered=True,
        hard_risk_flags=(HardRiskFlag(code="st_delisting", label="ST", source_id="market-cache"),),
        source_ids=("market-cache",), policy_version="attention-v2", deep_research_eligible=False,
    )
    monkeypatch.setattr("finscope.services.research_scan.build_scorecard", lambda **_kwargs: card)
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
    assert len(notifications) == 1
    assert notifications[0].dedupe_key == "scan:watchlist_cache:balanced:2026-07-25:600519.SH:hard_risk:st_delisting"


def test_scorecard_save_failure_creates_no_notification(tmp_path, monkeypatch) -> None:
    """A notification can only exist for a scorecard that was durably saved."""

    repository = _ready_repository(tmp_path / "save-failure-no-notification.sqlite3")
    from finscope.research import AttentionRating, HardRiskFlag, IndustryKind, ResearchScorecard, ResearchStyle
    from finscope.services.research_scan import scan_watchlist_from_cache

    card = ResearchScorecard(
        ts_code=SECURITY.ts_code, as_of=NOW, style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.UNKNOWN, score=0, rating=AttentionRating.AVOID,
        coverage_rate=0, factor_scores={"fundamental": None, "valuation": None, "technical": None, "event": None},
        hard_risk_triggered=True,
        hard_risk_flags=(HardRiskFlag(code="st_delisting", label="ST", source_id="market-cache"),),
        source_ids=("market-cache",), policy_version="attention-v2", deep_research_eligible=False,
    )
    monkeypatch.setattr("finscope.services.research_scan.build_scorecard", lambda **_kwargs: card)
    monkeypatch.setattr(
        repository, "save_scorecards_and_notifications",
        lambda _scorecards, _notifications: (_ for _ in ()).throw(RuntimeError("storage unavailable")),
    )

    with pytest.raises(RuntimeError, match="storage unavailable"):
        scan_watchlist_from_cache(
            repository, repository.list_watchlist_entries(enabled_only=True), as_of=NOW,
            notification_scope=WATCHLIST_CACHE_SCOPE, notification_trading_date="2026-07-25",
        )

    assert repository.list_notifications() == []


def test_cli_schedule_is_weekday_1800_asia_shanghai_and_run_once_is_explicit(tmp_path, monkeypatch) -> None:
    from finscope import cli

    captured: dict[str, object] = {}

    class FakeScheduler:
        def __init__(self, *, timezone):
            captured["timezone"] = timezone

        def add_job(self, func, trigger, *, id, replace_existing):
            captured.update(func=func, trigger=trigger, id=id, replace_existing=replace_existing)

        def start(self):
            captured["started"] = True

    monkeypatch.setattr(cli, "BackgroundScheduler", FakeScheduler)
    scheduler = cli.create_scheduler(lambda: None)
    trigger = captured["trigger"]
    assert scheduler is not None
    assert getattr(captured["timezone"], "key", None) == "Asia/Shanghai"
    assert trigger.fields[4].__str__() == "mon-fri"
    assert trigger.fields[5].__str__() == "18"

    calls: list[object] = []
    monkeypatch.setattr(cli, "run_scheduled_cache_scan", lambda repository, **kwargs: calls.append((repository, kwargs)))
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: cls(database_path=tmp_path / "cli.sqlite3")))
    assert cli.main(["scheduler", "--run-once"]) == 0
    assert len(calls) == 1
    assert getattr(calls[0][1]["as_of"].tzinfo, "key", None) == "Asia/Shanghai"


def test_cli_forwards_the_configured_stale_lease_bound(tmp_path, monkeypatch) -> None:
    from finscope import cli
    from finscope.config import Settings

    calls: list[dict[str, object]] = []
    monkeypatch.setattr(cli, "run_scheduled_cache_scan", lambda _repository, **kwargs: calls.append(kwargs))
    settings = Settings(
        database_path=tmp_path / "cli-stale.sqlite3", scheduled_scan_stale_lease_minutes=12,
    )
    cli._run_from_settings(settings)

    assert calls[0]["stale_lease_after"] == timedelta(minutes=12)


@pytest.mark.parametrize("minutes", [0, -1, True, "12"])
def test_stale_lease_setting_rejects_non_positive_or_non_integer_values(minutes) -> None:
    from finscope.config import Settings

    with pytest.raises(ValueError, match="scheduled_scan_stale_lease_minutes"):
        Settings(scheduled_scan_stale_lease_minutes=minutes)


def test_scheduled_runner_is_available_from_the_services_public_api() -> None:
    from finscope.services import run_scheduled_cache_scan

    assert callable(run_scheduled_cache_scan)


def test_importing_scheduled_runner_does_not_load_market_provider_modules() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import os, sys; sys.path.insert(0, os.path.abspath('src')); import finscope.services.scheduled_scan; "
            "print(int(any(name.startswith('finscope.data.akshare') or name.startswith('finscope.data.tushare') for name in sys.modules)))",
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip() == "0"
