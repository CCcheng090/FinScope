"""Deterministic CSI 300 scan over verified SQLite cache only."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from finscope.research import ResearchStyle, ScorePolicy
from finscope.services.research_scan import ScanResult, scan_watchlist_from_cache
from finscope.storage import SQLiteRepository
from finscope.watchlist import WatchlistEntry


@dataclass(frozen=True, slots=True)
class Csi300CacheScanOutcome:
    status: str
    error_code: str | None
    member_count: int
    cached_count: int
    missing_or_stale_count: int
    scan_result: ScanResult | None = None


def scan_csi300_from_cache(
    repository: SQLiteRepository,
    *,
    as_of: datetime | None = None,
    style: ResearchStyle = ResearchStyle.BALANCED,
    cache_max_age_days: int | None = None,
) -> Csi300CacheScanOutcome:
    """Score only CSI 300 members with fresh local bars; never fetch or notify."""

    now = as_of or datetime.now()
    max_age = cache_max_age_days if cache_max_age_days is not None else ScorePolicy().market_max_age_days
    members = repository.list_csi300_constituents()
    if not members:
        return Csi300CacheScanOutcome("unavailable", "csi300_directory_missing", 0, 0, 0)
    if len(members) != 300:
        return Csi300CacheScanOutcome(
            "unavailable", "csi300_directory_incomplete", len(members), 0, len(members),
        )

    entries: list[WatchlistEntry] = []
    for member in members:
        try:
            bars = repository.get_daily_bars(member.ts_code)
        except KeyError:
            continue
        if not bars:
            continue
        age_days = (now.date() - max(bar.traded_at for bar in bars).date()).days
        if age_days < 0 or age_days > max_age:
            continue
        entries.append(WatchlistEntry(ts_code=member.ts_code, name=member.name))

    if not entries:
        return Csi300CacheScanOutcome(
            "succeeded", None, len(members), 0, len(members),
            ScanResult((), (), 0),
        )
    result = scan_watchlist_from_cache(
        repository, entries, as_of=now, style=style, emit_notifications=False,
    )
    return Csi300CacheScanOutcome(
        "succeeded", None, len(members), len(entries), len(members) - len(entries), result,
    )
