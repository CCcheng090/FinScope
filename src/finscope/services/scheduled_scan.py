"""Durable, cache-only scheduled watchlist scan runner.

The runner deliberately imports neither market providers nor LLM clients.  It
uses the existing deterministic cache scanner only after it has recorded a
fenced ledger claim and verified that every enabled watchlist member has fresh
cached daily bars.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from finscope.research import ResearchStyle, ScorePolicy
from finscope.services.research_scan import ScanResult, scan_watchlist_from_cache
from finscope.storage import ScheduledScanRun, SQLiteRepository


WATCHLIST_CACHE_SCOPE = "watchlist_cache"
WATCHLIST_CACHE_MANUAL_SCOPE = "watchlist_cache_manual"
SHANGHAI_TIMEZONE = ZoneInfo("Asia/Shanghai")
CACHE_MISSING = "cache_missing"
CACHE_STALE = "cache_stale"
NO_ENABLED_WATCHLIST = "no_enabled_watchlist"
SCAN_FAILED = "cache_scan_failed"
ALREADY_CLAIMED = "already_claimed"
DEFAULT_STALE_LEASE_AFTER = timedelta(minutes=30)


@dataclass(frozen=True, slots=True)
class ScheduledScanOutcome:
    """Safe, operator-facing result of one cache-only scan request."""

    run: ScheduledScanRun | None
    status: str
    error_code: str | None
    scan_result: ScanResult | None = None


def _coerce_style(style: ResearchStyle | str) -> ResearchStyle:
    if isinstance(style, ResearchStyle):
        return style
    return ResearchStyle(str(style).strip().lower())


def _preflight_cache(
    repository: SQLiteRepository, *, entries: list, as_of: datetime, max_age_days: int
) -> str | None:
    """Return a safe skip code without fetching or judging external data."""

    if not entries:
        return NO_ENABLED_WATCHLIST
    for entry in entries:
        try:
            bars = repository.get_daily_bars(entry.ts_code)
        except KeyError:
            return CACHE_MISSING
        if not bars:
            return CACHE_MISSING
        age_days = (as_of.date() - max(bar.traded_at for bar in bars).date()).days
        if age_days < 0 or age_days > max_age_days:
            return CACHE_STALE
    return None


def run_scheduled_cache_scan(
    repository: SQLiteRepository,
    *,
    as_of: datetime | None = None,
    style: ResearchStyle | str = ResearchStyle.BALANCED,
    scope: str = WATCHLIST_CACHE_SCOPE,
    cache_max_age_days: int | None = None,
    retry_failed: bool = False,
    stale_lease_after: timedelta | None = DEFAULT_STALE_LEASE_AFTER,
) -> ScheduledScanOutcome:
    """Run one explicitly scoped deterministic scan against local SQLite only.

    ``scope`` defaults to the automatic ``watchlist_cache`` ledger. Explicit
    manual callers may use ``watchlist_cache_manual`` so a same-day user action
    does not consume the scheduled job's idempotence key. ``retry_failed``
    defaults to false so a scheduler cannot repeatedly retry a
    terminal failure.  An operator or a separately authorized manual entrypoint
    may pass true, which creates a fresh fenced ledger run ID.  A crashed
    ``running`` claim is recoverable only after ``stale_lease_after`` (30
    minutes by default); pass ``None`` to disable that recovery. Successful
    and skipped rows remain immutable for the trading date.
    """

    now = as_of or datetime.now(SHANGHAI_TIMEZONE)
    normalized_style = _coerce_style(style)
    max_age = cache_max_age_days if cache_max_age_days is not None else ScorePolicy().market_max_age_days
    if not isinstance(max_age, int) or isinstance(max_age, bool) or max_age < 1:
        raise ValueError("cache_max_age_days must be a positive integer")
    if stale_lease_after is not None and stale_lease_after <= timedelta(0):
        raise ValueError("stale_lease_after must be positive or None")
    trading_date = now.date().isoformat()
    run = repository.claim_scheduled_scan(
        scope=scope,
        style=normalized_style.value,
        trading_date=trading_date,
        retry_failed=retry_failed,
        retry_stale_after=stale_lease_after,
        now=now,
    )
    if run is None:
        existing = repository.get_scheduled_scan_run_for_key(
            scope=scope, style=normalized_style.value, trading_date=trading_date,
        )
        return ScheduledScanOutcome(run=existing, status="skipped", error_code=ALREADY_CLAIMED)

    try:
        entries = repository.list_watchlist_entries(enabled_only=True)
        skip_code = _preflight_cache(repository, entries=entries, as_of=now, max_age_days=max_age)
        if skip_code is not None:
            completed = repository.finish_scheduled_scan(
                run.run_id, status="skipped", error_code=skip_code, now=now,
            )
            return ScheduledScanOutcome(run=completed, status=completed.status, error_code=skip_code)
        result = scan_watchlist_from_cache(
            repository, entries, as_of=now, style=normalized_style,
            notification_scope=run.scope,
            notification_trading_date=trading_date,
        )
        completed = repository.finish_scheduled_scan(
            run.run_id,
            status="succeeded",
            scanned_count=len(result.scorecards),
            candidate_count=sum(card.deep_research_eligible for card in result.scorecards),
            notification_count=result.notifications_created,
            now=now,
        )
        return ScheduledScanOutcome(
            run=completed, status=completed.status, error_code=None, scan_result=result,
        )
    except Exception:
        # Never persist raw exception text: it may contain keys, URLs, or SQL
        # details. The ledger needs only a stable operator-safe error code.
        completed = repository.finish_scheduled_scan(
            run.run_id, status="failed", error_code=SCAN_FAILED, now=now,
        )
        return ScheduledScanOutcome(run=completed, status=completed.status, error_code=SCAN_FAILED)


def recalculate_watchlist_from_cache(
    repository: SQLiteRepository,
    *,
    as_of: datetime | None = None,
    style: ResearchStyle | str = ResearchStyle.BALANCED,
    cache_max_age_days: int | None = None,
) -> ScheduledScanOutcome:
    """Rebuild scorecards from current SQLite facts without a ledger claim or notifications."""

    now = as_of or datetime.now(SHANGHAI_TIMEZONE)
    normalized_style = _coerce_style(style)
    max_age = cache_max_age_days if cache_max_age_days is not None else ScorePolicy().market_max_age_days
    if not isinstance(max_age, int) or isinstance(max_age, bool) or max_age < 1:
        raise ValueError("cache_max_age_days must be a positive integer")
    try:
        entries = repository.list_watchlist_entries(enabled_only=True)
        skip_code = _preflight_cache(repository, entries=entries, as_of=now, max_age_days=max_age)
        if skip_code is not None:
            return ScheduledScanOutcome(run=None, status="skipped", error_code=skip_code)
        result = scan_watchlist_from_cache(
            repository, entries, as_of=now, style=normalized_style, emit_notifications=False,
        )
        return ScheduledScanOutcome(run=None, status="succeeded", error_code=None, scan_result=result)
    except Exception:
        return ScheduledScanOutcome(run=None, status="failed", error_code=SCAN_FAILED)
