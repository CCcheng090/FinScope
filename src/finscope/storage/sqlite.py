"""Small, dependency-free SQLite repository used by the FinScope data layer."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections.abc import Iterable, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from finscope.data.models import Csi300Constituent, DailyBar, IntradayBar, Security
from finscope.models import ResearchBrief, SourceReference, StockEvent
from finscope.research.scoring import (
    FinancialSnapshot,
    IndustryProfile,
    RATING_LABELS,
    ResearchScorecard,
    compute_score_with_spec,
)
from finscope.research.strategy_registry import get_builtin_strategy_for_style
from finscope.research.facts import (
    RiskSnapshot,
    SourceStatus,
    ValuationSnapshot,
    VerifiedEvent,
    VerifiedRiskPenalty,
)
from finscope.signals.config import SignalRuleConfig
from finscope.storage.db_adapter import DatabaseAdapter, SQLiteAdapter
from finscope.watchlist.models import WatchlistEntry

DEFAULT_LOCAL_USER_ID = "local-owner"


class Csi300CacheRefreshLeaseActiveError(ValueError):
    """A running CSI 300 refresh still has a lease owned by a live worker."""


@dataclass(frozen=True, slots=True)
class SyncRun:
    """Persisted outcome of one provider-to-cache synchronization."""

    run_id: str
    status: str
    started_at: datetime
    completed_at: datetime | None
    symbols: tuple[str, ...]
    start_date: str | None
    end_date: str | None
    provider_name: str
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class Notification:
    notification_id: str
    ts_code: str
    category: str
    title: str
    body: str
    created_at: datetime
    read_at: datetime | None = None
    dedupe_key: str | None = None
    # `created` describes the result of add_notification.  Rows returned by
    # list_notifications are existing records, so they retain the backwards-
    # compatible default of True.
    created: bool = True
    user_id: str = DEFAULT_LOCAL_USER_ID


@dataclass(frozen=True, slots=True)
class ScheduledScanRun:
    """One durable claim for a scheduled, deterministic cache scan.

    A `(scope, style, trading_date)` job has one current ledger row.  A caller
    may reclaim a stuck `running` row only by passing an explicit
    ``retry_stale_after`` duration.  A failed terminal row can also be retried
    only when ``retry_failed=True``; succeeded and skipped rows are immutable.
    """

    run_id: str
    scope: str
    style: str
    trading_date: str
    status: str
    started_at: datetime
    completed_at: datetime | None
    scanned_count: int
    candidate_count: int
    notification_count: int
    attempt_count: int
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class MarketRankingItem:
    """One validated item in a user-refreshed A-share market ranking."""

    ranking_type: Literal["gainers", "losers", "volume", "amount"]
    rank: int
    ts_code: str
    name: str
    latest_price: float
    change_percent: float
    volume: float
    amount: float
    as_of: datetime
    industry_name: str | None = None
    industry_source: str | None = None
    industry_checked_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class MarketRankingsCache:
    """The most recently retained market-ranking cache and its source state."""

    state: Literal["data_missing", "available", "unavailable"]
    source: str
    checked_at: datetime | None
    error_code: str | None
    items: dict[str, tuple[MarketRankingItem, ...]]


@dataclass(frozen=True, slots=True)
class IntradayCacheStatus:
    state: Literal["data_missing", "available", "unavailable"]
    ts_code: str
    period: str
    session_date: str
    checked_at: datetime | None
    as_of: datetime | None
    error_code: str | None


@dataclass(frozen=True, slots=True)
class Csi300UniverseStatus:
    state: Literal["data_missing", "available", "unavailable"]
    checked_at: datetime | None
    as_of: datetime | None
    source_id: str | None
    member_count: int
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class Csi300CacheRefreshRun:
    """Durable progress summary for one frozen CSI 300 cache refresh."""

    run_id: str
    universe_source_id: str
    universe_snapshot_hash: str
    member_count: int
    total_count: int
    status: str
    succeeded_count: int
    partial_count: int
    failed_count: int
    skipped_count: int
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime
    lease_owner: str | None
    lease_expires_at: datetime | None
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class Csi300CacheRefreshItem:
    """Durable per-security work item for a CSI 300 cache refresh."""

    run_id: str
    ts_code: str
    name: str
    status: str
    attempt_count: int
    daily_state: str
    financial_state: str
    industry_state: str
    valuation_state: str
    risk_state: str
    scorecard_recalculated: bool
    error_code: str | None
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime
    lease_owner: str | None
    lease_expires_at: datetime | None


class ResearchRunInputSnapshot(BaseModel):
    """Frozen, self-contained input supplied to one scorecard research run.

    It deliberately embeds the source objects instead of source IDs alone.
    History must remain truthful when the live cache is refreshed or pruned.
    """

    model_config = ConfigDict(frozen=True)

    version: Literal["scorecard-research-v1"] = "scorecard-research-v1"
    scorecard_id: str = Field(min_length=1)
    scorecard: ResearchScorecard
    sources: tuple[SourceReference, ...]
    resolved_source_ids: tuple[str, ...] = ()
    unresolved_source_ids: tuple[str, ...] = ()
    data_gaps: tuple[str, ...] = ()

    @model_validator(mode="after")
    def snapshot_members_must_be_consistent(self) -> "ResearchRunInputSnapshot":
        expected_scorecard_id = (
            f"scorecard-{self.scorecard.ts_code}-{self.scorecard.as_of:%Y%m%d%H%M%S}-"
            f"{self.scorecard.style.value}"
        )
        if self.scorecard_id != expected_scorecard_id:
            raise ValueError("snapshot scorecard identity does not match scorecard")
        source_ids = tuple(item.source_id for item in self.sources)
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("snapshot sources are not unique")
        expected_derived_id = (
            f"derived-scorecard-{self.scorecard.ts_code}-{self.scorecard.as_of:%Y%m%d%H%M%S}-"
            f"{self.scorecard.style.value}"
        )
        if expected_derived_id not in source_ids:
            raise ValueError("snapshot has no derived scorecard source")
        if not set(self.resolved_source_ids).issubset(source_ids):
            raise ValueError("snapshot resolved source is missing")
        if set(self.resolved_source_ids) & set(self.unresolved_source_ids):
            raise ValueError("snapshot source is both resolved and unresolved")
        if set(self.unresolved_source_ids) & set(source_ids):
            raise ValueError("snapshot unresolved source must not have an embedded source record")
        return self

    @property
    def sources_by_id(self) -> dict[str, SourceReference]:
        return {item.source_id: item for item in self.sources}


@dataclass(frozen=True, slots=True)
class ArchivedResearchRun:
    """One stored research result and its optional immutable input snapshot."""

    run_id: str
    ts_code: str
    scorecard_id: str | None
    brief: ResearchBrief
    model_name: str
    prompt_version: str
    created_at: datetime
    snapshot: ResearchRunInputSnapshot | None
    snapshot_state: Literal["valid", "legacy_missing", "invalid"]


@dataclass(frozen=True, slots=True)
class ScreenerSnapshotRow:
    """Materialized single-row projection for fast full-market screening."""

    ts_code: str
    name: str
    industry_name: str | None
    latest_price: float | None
    change_percent: float | None
    turnover_rate: float | None
    volume: float | None
    amount: float | None
    pe_ttm: float | None
    pb: float | None
    hot_rank: int | None
    is_csi300: bool
    in_watchlist: bool
    score: float | None
    rating: str | None
    coverage_rate: float | None
    hard_risk_triggered: bool
    risk_penalty: float
    risk_label: str
    risk_tone: str
    risk_qualified_wording: str
    reason: str
    data_gaps: tuple[str, ...]
    as_of: datetime | None
    updated_at: datetime
    technical_score: float | None = None
    fundamental_score: float | None = None
    valuation_score: float | None = None
    event_delta: float = 0.0
    technical_rating: str | None = None
    liquidity_position_score: float | None = None
    risk_lowvol_score: float | None = None
    momentum_score: float | None = None
    momentum_rating: str | None = None
    momentum_coverage: float | None = None
    balanced_score: float | None = None
    balanced_rating: str | None = None
    balanced_coverage: float | None = None
    value_score: float | None = None
    value_rating: str | None = None
    value_coverage: float | None = None


@dataclass(frozen=True, slots=True)
class ScreenerPage:
    """Paginated screener result with aggregate counts and available industries."""

    items: tuple[ScreenerSnapshotRow, ...]
    total: int
    page: int
    page_size: int
    industries: tuple[str, ...]
    summary: dict[str, object]


@dataclass(frozen=True, slots=True)
class HotStockItem:
    """One ranked popular/active stock card for the homepage strip."""

    category: Literal["popularity", "amount", "gainers", "high_score"]
    rank: int
    ts_code: str
    name: str
    industry_name: str | None
    latest_price: float | None
    change_percent: float | None
    amount: float | None
    score: float | None
    rating: str | None
    hard_risk_triggered: bool
    risk_label: str | None
    risk_tone: str | None
    source_id: str | None
    as_of: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class ResearchJob:
    """Durable background job record for async LLM research brief generation."""

    job_id: str
    ts_code: str
    name: str
    status: Literal["queued", "running", "succeeded", "failed"]
    stage: str
    run_id: str | None
    notification_id: str | None
    error_code: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime
    user_id: str = DEFAULT_LOCAL_USER_ID
    quota_state: Literal["none", "reserved", "consumed", "refunded"] = "none"


@dataclass(frozen=True, slots=True)
class UserRecord:
    """Persisted multi-tenant user account."""

    user_id: str
    email: str
    display_name: str
    password_hash: str
    role: Literal["user", "admin"]
    is_active: bool
    invited_by_code: str | None
    created_at: datetime
    last_login_at: datetime | None = None
    brief_quota_total: int = 5
    brief_quota_used: int = 0
    brief_quota_reserved: int = 0

    @property
    def brief_quota_remaining(self) -> int:
        return max(0, self.brief_quota_total - self.brief_quota_used - self.brief_quota_reserved)


@dataclass(frozen=True, slots=True)
class InviteCodeRecord:
    """Admin-issued invitation code gating beta user registration."""

    code: str
    created_by_user_id: str
    max_uses: int
    used_count: int
    note: str
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    initial_brief_quota: int | None = None


@dataclass(frozen=True, slots=True)
class UserSessionRecord:
    """Durable refresh-token session row supporting rotation and revocation."""

    session_id: str
    user_id: str
    refresh_token_hash: str
    user_agent: str
    ip_address: str
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime


class SQLiteRepository:
    """Store validated market records and multi-tenant user state with idempotent writes.

    Supports both local SQLite (default) and production PostgreSQL 16 when an
    external ``DatabaseAdapter`` is injected.
    """

    def __init__(
        self,
        database_path: str | Path,
        *,
        read_only: bool = False,
        db_adapter: DatabaseAdapter | None = None,
    ) -> None:
        self.database_path = Path(database_path)
        self.read_only = read_only
        self._adapter: DatabaseAdapter = db_adapter or SQLiteAdapter(
            database_path, read_only=read_only,
        )
        self._dialect = getattr(self._adapter, "dialect", "sqlite")
        if self._dialect == "sqlite" and not self.read_only:
            self._initialize()

    @contextmanager
    def _connection(self):
        with self._adapter.connection() as connection:
            yield connection

    def close(self) -> None:
        self._adapter.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            # WAL keeps status polling readers from blocking the two explicit
            # refresh workers.  This is persistent database configuration,
            # not a browser-triggered provider side effect.
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS securities (
                    ts_code TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS security_directory (
                    ts_code TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    exchange TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sources (
                    source_id TEXT PRIMARY KEY,
                    source_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    url TEXT,
                    excerpt TEXT NOT NULL DEFAULT '',
                    stored_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS daily_bars (
                    ts_code TEXT NOT NULL,
                    traded_at TEXT NOT NULL,
                    open REAL NOT NULL,
                    high REAL NOT NULL,
                    low REAL NOT NULL,
                    close REAL NOT NULL,
                    volume REAL NOT NULL,
                    source_id TEXT NOT NULL,
                    PRIMARY KEY (ts_code, traded_at),
                    FOREIGN KEY (ts_code) REFERENCES securities(ts_code),
                    FOREIGN KEY (source_id) REFERENCES sources(source_id)
                );

                CREATE TABLE IF NOT EXISTS intraday_bars (
                    ts_code TEXT NOT NULL,
                    period TEXT NOT NULL CHECK (period IN ('1', '5', '15', '30', '60')),
                    traded_at TEXT NOT NULL,
                    open REAL NOT NULL,
                    high REAL NOT NULL,
                    low REAL NOT NULL,
                    close REAL NOT NULL,
                    volume REAL NOT NULL,
                    source_id TEXT NOT NULL,
                    PRIMARY KEY (ts_code, period, traded_at),
                    FOREIGN KEY (ts_code) REFERENCES securities(ts_code),
                    FOREIGN KEY (source_id) REFERENCES sources(source_id)
                );

                CREATE TABLE IF NOT EXISTS intraday_cache_status (
                    ts_code TEXT NOT NULL,
                    period TEXT NOT NULL CHECK (period IN ('1', '5', '15', '30', '60')),
                    session_date TEXT NOT NULL,
                    state TEXT NOT NULL CHECK (state IN ('available', 'unavailable')),
                    checked_at TEXT NOT NULL,
                    as_of TEXT,
                    error_code TEXT,
                    PRIMARY KEY (ts_code, period, session_date)
                );

                CREATE TABLE IF NOT EXISTS sync_runs (
                    run_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    symbols_json TEXT NOT NULL,
                    start_date TEXT,
                    end_date TEXT,
                    provider_name TEXT NOT NULL,
                    error_code TEXT
                );

                CREATE TABLE IF NOT EXISTS watchlist (
                    ts_code TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
                    added_at TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS signal_events (
                    event_id TEXT PRIMARY KEY,
                    ts_code TEXT NOT NULL,
                    name TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    detected_at TEXT NOT NULL,
                    trigger_reason TEXT NOT NULL,
                    trigger_value REAL,
                    source_ids_json TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    origin TEXT NOT NULL DEFAULT 'legacy'
                );

                CREATE TABLE IF NOT EXISTS signal_rule_config (
                    config_id INTEGER PRIMARY KEY CHECK (config_id = 1),
                    config_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS financial_snapshots (
                    ts_code TEXT PRIMARY KEY,
                    snapshot_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS industry_profiles (
                    ts_code TEXT PRIMARY KEY,
                    profile_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS peer_industry_profiles (
                    ts_code TEXT PRIMARY KEY,
                    profile_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS research_scorecards (
                    scorecard_id TEXT PRIMARY KEY,
                    ts_code TEXT NOT NULL,
                    as_of TEXT NOT NULL,
                    style TEXT NOT NULL,
                    scorecard_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE(ts_code, as_of, style)
                );

                CREATE TABLE IF NOT EXISTS research_runs (
                    run_id TEXT PRIMARY KEY,
                    ts_code TEXT NOT NULL,
                    scorecard_id TEXT,
                    model_name TEXT NOT NULL,
                    prompt_version TEXT NOT NULL,
                    brief_json TEXT NOT NULL,
                    input_snapshot_json TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS notifications (
                    notification_id TEXT PRIMARY KEY,
                    ts_code TEXT NOT NULL,
                    category TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    read_at TEXT,
                    dedupe_key TEXT
                );

                CREATE TABLE IF NOT EXISTS scheduled_scan_runs (
                    run_id TEXT PRIMARY KEY,
                    scope TEXT NOT NULL,
                    style TEXT NOT NULL,
                    trading_date TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'skipped', 'failed')),
                    started_at TEXT NOT NULL,
                    completed_at TEXT,
                    scanned_count INTEGER NOT NULL DEFAULT 0 CHECK (scanned_count >= 0),
                    candidate_count INTEGER NOT NULL DEFAULT 0 CHECK (candidate_count >= 0),
                    notification_count INTEGER NOT NULL DEFAULT 0 CHECK (notification_count >= 0),
                    attempt_count INTEGER NOT NULL DEFAULT 1 CHECK (attempt_count >= 1),
                    error_code TEXT,
                    UNIQUE(scope, style, trading_date)
                );

                CREATE TABLE IF NOT EXISTS valuation_snapshots (
                    ts_code TEXT PRIMARY KEY,
                    snapshot_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS source_statuses (
                    ts_code TEXT NOT NULL,
                    domain TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    endpoint TEXT NOT NULL,
                    status_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (ts_code, domain, provider, endpoint)
                );

                CREATE TABLE IF NOT EXISTS verified_events (
                    event_id TEXT PRIMARY KEY,
                    ts_code TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    event_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS risk_snapshots (
                    ts_code TEXT PRIMARY KEY,
                    snapshot_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS verified_risk_penalties (
                    ts_code TEXT NOT NULL,
                    code TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    penalty_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (ts_code, code, source_id)
                );

                CREATE TABLE IF NOT EXISTS market_ranking_status (
                    status_id INTEGER PRIMARY KEY CHECK (status_id = 1),
                    source TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('available', 'unavailable')),
                    checked_at TEXT NOT NULL,
                    error_code TEXT
                );

                CREATE TABLE IF NOT EXISTS market_ranking_items (
                    ranking_type TEXT NOT NULL CHECK (ranking_type IN ('gainers', 'losers', 'volume', 'amount')),
                    rank INTEGER NOT NULL CHECK (rank >= 1 AND rank <= 10),
                    ts_code TEXT NOT NULL,
                    name TEXT NOT NULL,
                    latest_price REAL NOT NULL,
                    change_percent REAL NOT NULL,
                    volume REAL NOT NULL,
                    amount REAL NOT NULL,
                    as_of TEXT NOT NULL,
                    refreshed_at TEXT NOT NULL,
                    industry_name TEXT,
                    industry_source TEXT,
                    industry_checked_at TEXT,
                    PRIMARY KEY (ranking_type, rank)
                );

                CREATE TABLE IF NOT EXISTS csi300_universe_status (
                    status_id INTEGER PRIMARY KEY CHECK (status_id = 1),
                    status TEXT NOT NULL CHECK (status IN ('available', 'unavailable')),
                    checked_at TEXT NOT NULL,
                    as_of TEXT,
                    source_id TEXT,
                    error_code TEXT,
                    FOREIGN KEY (source_id) REFERENCES sources(source_id)
                );

                CREATE TABLE IF NOT EXISTS csi300_constituents (
                    ts_code TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    as_of TEXT NOT NULL,
                    source_id TEXT NOT NULL,
                    synced_at TEXT NOT NULL,
                    FOREIGN KEY (source_id) REFERENCES sources(source_id)
                );

                CREATE TABLE IF NOT EXISTS csi300_cache_refresh_runs (
                    run_id TEXT PRIMARY KEY,
                    universe_source_id TEXT NOT NULL CHECK (length(universe_source_id) > 0),
                    universe_snapshot_hash TEXT NOT NULL CHECK (length(universe_snapshot_hash) > 0),
                    member_count INTEGER NOT NULL CHECK (member_count = 300),
                    total_count INTEGER NOT NULL DEFAULT 300 CHECK (total_count = 300),
                    status TEXT NOT NULL CHECK (
                        status IN ('queued', 'running', 'partial', 'completed', 'failed', 'stopped')
                    ),
                    succeeded_count INTEGER NOT NULL DEFAULT 0 CHECK (succeeded_count >= 0),
                    partial_count INTEGER NOT NULL DEFAULT 0 CHECK (partial_count >= 0),
                    failed_count INTEGER NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
                    skipped_count INTEGER NOT NULL DEFAULT 0 CHECK (skipped_count >= 0),
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    updated_at TEXT NOT NULL,
                    lease_owner TEXT,
                    lease_expires_at TEXT,
                    error_code TEXT CHECK (
                        error_code IS NULL OR (
                            length(error_code) BETWEEN 1 AND 80
                            AND error_code NOT GLOB '*[^a-z0-9_]*'
                        )
                    ),
                    CHECK (
                        succeeded_count + partial_count + failed_count + skipped_count
                        <= member_count
                    )
                );

                CREATE TABLE IF NOT EXISTS csi300_cache_refresh_items (
                    run_id TEXT NOT NULL,
                    ts_code TEXT NOT NULL CHECK (
                        ts_code GLOB '[0-9][0-9][0-9][0-9][0-9][0-9].SZ'
                        OR ts_code GLOB '[0-9][0-9][0-9][0-9][0-9][0-9].SH'
                    ),
                    name TEXT NOT NULL CHECK (length(name) > 0),
                    status TEXT NOT NULL CHECK (
                        status IN ('pending', 'running', 'succeeded', 'partial', 'failed', 'skipped')
                    ),
                    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
                    daily_state TEXT NOT NULL DEFAULT 'pending' CHECK (
                        daily_state IN ('pending', 'succeeded', 'partial', 'failed', 'skipped',
                            'available', 'unavailable', 'data_missing', 'not_applicable')
                    ),
                    financial_state TEXT NOT NULL DEFAULT 'pending' CHECK (
                        financial_state IN ('pending', 'succeeded', 'partial', 'failed', 'skipped',
                            'available', 'unavailable', 'data_missing', 'not_applicable')
                    ),
                    industry_state TEXT NOT NULL DEFAULT 'pending' CHECK (
                        industry_state IN ('pending', 'succeeded', 'partial', 'failed', 'skipped',
                            'available', 'unavailable', 'data_missing', 'not_applicable')
                    ),
                    valuation_state TEXT NOT NULL DEFAULT 'pending' CHECK (
                        valuation_state IN ('pending', 'succeeded', 'partial', 'failed', 'skipped',
                            'available', 'unavailable', 'data_missing', 'not_applicable')
                    ),
                    risk_state TEXT NOT NULL DEFAULT 'pending' CHECK (
                        risk_state IN ('pending', 'succeeded', 'partial', 'failed', 'skipped',
                            'available', 'unavailable', 'data_missing', 'not_applicable')
                    ),
                    scorecard_recalculated INTEGER NOT NULL DEFAULT 0 CHECK (
                        scorecard_recalculated IN (0, 1)
                    ),
                    error_code TEXT CHECK (
                        error_code IS NULL OR (
                            length(error_code) BETWEEN 1 AND 80
                            AND error_code NOT GLOB '*[^a-z0-9_]*'
                        )
                    ),
                    started_at TEXT,
                    completed_at TEXT,
                    updated_at TEXT NOT NULL,
                    lease_owner TEXT,
                    lease_expires_at TEXT,
                    PRIMARY KEY (run_id, ts_code),
                    FOREIGN KEY (run_id) REFERENCES csi300_cache_refresh_runs(run_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_daily_bars_symbol_date
                    ON daily_bars(ts_code, traded_at);
                CREATE INDEX IF NOT EXISTS idx_intraday_bars_symbol_period_time
                    ON intraday_bars(ts_code, period, traded_at);
                CREATE INDEX IF NOT EXISTS idx_security_directory_name
                    ON security_directory(name, ts_code);
                CREATE INDEX IF NOT EXISTS idx_sync_runs_started_at
                    ON sync_runs(started_at DESC);
                CREATE INDEX IF NOT EXISTS idx_watchlist_enabled
                    ON watchlist(enabled, ts_code);
                CREATE INDEX IF NOT EXISTS idx_signal_events_occurred_at
                    ON signal_events(occurred_at DESC, event_id DESC);
                CREATE INDEX IF NOT EXISTS idx_signal_events_symbol_occurred_at
                    ON signal_events(ts_code, occurred_at DESC);
                CREATE INDEX IF NOT EXISTS idx_scorecards_symbol_time
                    ON research_scorecards(ts_code, as_of DESC);
                CREATE INDEX IF NOT EXISTS idx_notifications_unread
                    ON notifications(read_at, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_scheduled_scan_runs_latest
                    ON scheduled_scan_runs(started_at DESC, run_id DESC);
                CREATE INDEX IF NOT EXISTS idx_scheduled_scan_runs_scope_date
                    ON scheduled_scan_runs(scope, trading_date DESC, started_at DESC);
                CREATE INDEX IF NOT EXISTS idx_source_statuses_symbol_domain
                    ON source_statuses(ts_code, domain, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_verified_events_symbol_time
                    ON verified_events(ts_code, occurred_at DESC);
                CREATE INDEX IF NOT EXISTS idx_verified_risk_penalties_symbol
                    ON verified_risk_penalties(ts_code, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_market_ranking_items_type_rank
                    ON market_ranking_items(ranking_type, rank);
                CREATE INDEX IF NOT EXISTS idx_csi300_constituents_source
                    ON csi300_constituents(source_id, ts_code);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_csi300_cache_refresh_one_active
                    ON csi300_cache_refresh_runs((1))
                    WHERE status IN ('queued', 'running');
                CREATE INDEX IF NOT EXISTS idx_csi300_cache_refresh_runs_latest
                    ON csi300_cache_refresh_runs(created_at DESC, run_id DESC);
                CREATE INDEX IF NOT EXISTS idx_csi300_cache_refresh_items_claim
                    ON csi300_cache_refresh_items(run_id, status, ts_code);

                CREATE TABLE IF NOT EXISTS stock_screener_snapshot (
                    ts_code TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    industry_name TEXT,
                    latest_price REAL,
                    change_percent REAL,
                    turnover_rate REAL,
                    volume REAL,
                    amount REAL,
                    pe_ttm REAL,
                    pb REAL,
                    hot_rank INTEGER,
                    is_csi300 INTEGER NOT NULL DEFAULT 0 CHECK (is_csi300 IN (0, 1)),
                    in_watchlist INTEGER NOT NULL DEFAULT 0 CHECK (in_watchlist IN (0, 1)),
                    score REAL,
                    rating TEXT,
                    coverage_rate REAL,
                    hard_risk_triggered INTEGER NOT NULL DEFAULT 0 CHECK (hard_risk_triggered IN (0, 1)),
                    risk_penalty REAL NOT NULL DEFAULT 0,
                    risk_label TEXT NOT NULL DEFAULT '硬风险核查未覆盖',
                    risk_tone TEXT NOT NULL DEFAULT 'uncovered',
                    risk_qualified_wording TEXT NOT NULL DEFAULT '尚无已保存的硬风险核查快照；数据缺失不代表无风险。',
                    reason TEXT NOT NULL DEFAULT '等待评分计算',
                    data_gaps_json TEXT NOT NULL DEFAULT '[]',
                    as_of TEXT,
                    updated_at TEXT NOT NULL,
                    technical_score REAL,
                    fundamental_score REAL,
                    valuation_score REAL,
                    event_delta REAL NOT NULL DEFAULT 0,
                    technical_rating TEXT,
                    liquidity_position_score REAL,
                    risk_lowvol_score REAL,
                    momentum_score REAL,
                    momentum_rating TEXT,
                    momentum_coverage REAL,
                    balanced_score REAL,
                    balanced_rating TEXT,
                    balanced_coverage REAL,
                    value_score REAL,
                    value_rating TEXT,
                    value_coverage REAL
                );

                CREATE TABLE IF NOT EXISTS hot_stocks (
                    category TEXT NOT NULL CHECK (category IN ('popularity', 'amount', 'gainers', 'high_score')),
                    rank INTEGER NOT NULL CHECK (rank >= 1),
                    ts_code TEXT NOT NULL,
                    name TEXT NOT NULL,
                    industry_name TEXT,
                    latest_price REAL,
                    change_percent REAL,
                    amount REAL,
                    score REAL,
                    rating TEXT,
                    hard_risk_triggered INTEGER NOT NULL DEFAULT 0 CHECK (hard_risk_triggered IN (0, 1)),
                    risk_label TEXT,
                    risk_tone TEXT,
                    source_id TEXT,
                    as_of TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (category, rank)
                );

                CREATE TABLE IF NOT EXISTS research_jobs (
                    quota_state TEXT NOT NULL DEFAULT 'none' CHECK (quota_state IN ('none', 'reserved', 'consumed', 'refunded')),
                    job_id TEXT PRIMARY KEY,
                    ts_code TEXT NOT NULL,
                    name TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
                    stage TEXT NOT NULL DEFAULT 'queued',
                    run_id TEXT,
                    notification_id TEXT,
                    error_code TEXT,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS runtime_settings (
                    setting_key TEXT PRIMARY KEY,
                    setting_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS users (
                    brief_quota_total INTEGER NOT NULL DEFAULT 5 CHECK (brief_quota_total >= 0),
                    brief_quota_used INTEGER NOT NULL DEFAULT 0 CHECK (brief_quota_used >= 0),
                    brief_quota_reserved INTEGER NOT NULL DEFAULT 0 CHECK (brief_quota_reserved >= 0),
                    user_id TEXT PRIMARY KEY,
                    email TEXT NOT NULL UNIQUE,
                    display_name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
                    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
                    invited_by_code TEXT,
                    created_at TEXT NOT NULL,
                    last_login_at TEXT
                );

                CREATE TABLE IF NOT EXISTS brief_quota_ledger (
                    entry_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
                    delta INTEGER NOT NULL,
                    reason TEXT NOT NULL CHECK (reason IN ('initial_trial', 'reserve', 'consume', 'refund', 'admin_adjust')),
                    reference_id TEXT,
                    note TEXT NOT NULL DEFAULT '',
                    actor_user_id TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_brief_quota_ledger_user_created ON brief_quota_ledger(user_id, created_at DESC);
                CREATE TABLE IF NOT EXISTS invite_codes (
                    initial_brief_quota INTEGER CHECK (initial_brief_quota IS NULL OR initial_brief_quota >= 0),
                    code TEXT PRIMARY KEY,
                    created_by_user_id TEXT NOT NULL,
                    max_uses INTEGER NOT NULL DEFAULT 1 CHECK (max_uses >= 1),
                    used_count INTEGER NOT NULL DEFAULT 0 CHECK (used_count >= 0 AND used_count <= max_uses),
                    note TEXT NOT NULL DEFAULT '',
                    expires_at TEXT,
                    revoked_at TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS user_sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    refresh_token_hash TEXT NOT NULL UNIQUE,
                    user_agent TEXT NOT NULL DEFAULT '',
                    ip_address TEXT NOT NULL DEFAULT '',
                    expires_at TEXT NOT NULL,
                    revoked_at TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS user_watchlists (
                    user_id TEXT NOT NULL,
                    ts_code TEXT NOT NULL,
                    name TEXT NOT NULL,
                    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
                    added_at TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (user_id, ts_code)
                );

                CREATE TABLE IF NOT EXISTS user_settings (
                    user_id TEXT NOT NULL,
                    setting_key TEXT NOT NULL,
                    setting_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (user_id, setting_key)
                );

                CREATE INDEX IF NOT EXISTS idx_user_watchlists_user_enabled
                    ON user_watchlists(user_id, enabled, ts_code);
                CREATE INDEX IF NOT EXISTS idx_user_sessions_user
                    ON user_sessions(user_id, expires_at DESC);

                CREATE INDEX IF NOT EXISTS idx_screener_score
                    ON stock_screener_snapshot(score DESC, ts_code ASC);
                CREATE INDEX IF NOT EXISTS idx_screener_hot
                    ON stock_screener_snapshot(hot_rank ASC, amount DESC);
                CREATE INDEX IF NOT EXISTS idx_screener_amount
                    ON stock_screener_snapshot(amount DESC, ts_code ASC);
                CREATE INDEX IF NOT EXISTS idx_screener_change
                    ON stock_screener_snapshot(change_percent DESC, ts_code ASC);
                CREATE INDEX IF NOT EXISTS idx_screener_industry
                    ON stock_screener_snapshot(industry_name, score DESC);
                CREATE INDEX IF NOT EXISTS idx_screener_watchlist
                    ON stock_screener_snapshot(in_watchlist, score DESC);
                CREATE INDEX IF NOT EXISTS idx_screener_csi300
                    ON stock_screener_snapshot(is_csi300, score DESC);
                CREATE INDEX IF NOT EXISTS idx_hot_stocks_cat_rank
                    ON hot_stocks(category, rank ASC);
                CREATE INDEX IF NOT EXISTS idx_research_jobs_ts_created
                    ON research_jobs(ts_code, created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_research_jobs_created
                    ON research_jobs(created_at DESC);
                """
            )
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(signal_events)").fetchall()
            }
            if "origin" not in columns:
                connection.execute(
                    "ALTER TABLE signal_events ADD COLUMN origin TEXT NOT NULL DEFAULT 'legacy'"
                )
            research_run_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(research_runs)").fetchall()
            }
            if "input_snapshot_json" not in research_run_columns:
                connection.execute("ALTER TABLE research_runs ADD COLUMN input_snapshot_json TEXT")
            if "user_id" not in research_run_columns:
                connection.execute(
                    f"ALTER TABLE research_runs ADD COLUMN user_id TEXT NOT NULL DEFAULT '{DEFAULT_LOCAL_USER_ID}'"
                )
            notification_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(notifications)").fetchall()
            }
            if "dedupe_key" not in notification_columns:
                connection.execute("ALTER TABLE notifications ADD COLUMN dedupe_key TEXT")
            if "user_id" not in notification_columns:
                connection.execute(
                    f"ALTER TABLE notifications ADD COLUMN user_id TEXT NOT NULL DEFAULT '{DEFAULT_LOCAL_USER_ID}'"
                )
            quota_columns = (
                ("users", "brief_quota_total INTEGER NOT NULL DEFAULT 5 CHECK (brief_quota_total >= 0)"),
                ("users", "brief_quota_used INTEGER NOT NULL DEFAULT 0 CHECK (brief_quota_used >= 0)"),
                ("users", "brief_quota_reserved INTEGER NOT NULL DEFAULT 0 CHECK (brief_quota_reserved >= 0)"),
                ("invite_codes", "initial_brief_quota INTEGER CHECK (initial_brief_quota IS NULL OR initial_brief_quota >= 0)"),
                ("research_jobs", "quota_state TEXT NOT NULL DEFAULT 'none' CHECK (quota_state IN ('none', 'reserved', 'consumed', 'refunded'))"),
            )
            for table, definition in quota_columns:
                columns = connection.execute(f"PRAGMA table_info({table})").fetchall()
                if definition.split()[0] not in {row["name"] for row in columns}:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {definition}")

            research_job_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(research_jobs)").fetchall()
            }
            if "user_id" not in research_job_columns:
                connection.execute(
                    f"ALTER TABLE research_jobs ADD COLUMN user_id TEXT NOT NULL DEFAULT '{DEFAULT_LOCAL_USER_ID}'"
                )
            market_ranking_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(market_ranking_items)").fetchall()
            }
            for column in ("industry_name", "industry_source", "industry_checked_at"):
                if column not in market_ranking_columns:
                    connection.execute(f"ALTER TABLE market_ranking_items ADD COLUMN {column} TEXT")
            csi300_refresh_run_columns = {
                row["name"]
                for row in connection.execute(
                    "PRAGMA table_info(csi300_cache_refresh_runs)"
                ).fetchall()
            }
            if "total_count" not in csi300_refresh_run_columns:
                connection.execute(
                    """ALTER TABLE csi300_cache_refresh_runs
                    ADD COLUMN total_count INTEGER NOT NULL DEFAULT 300
                    CHECK (total_count = 300)"""
                )
            screener_columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(stock_screener_snapshot)").fetchall()
            }
            for col_name, col_ddl in (
                ("technical_score", "REAL"),
                ("fundamental_score", "REAL"),
                ("valuation_score", "REAL"),
                ("event_delta", "REAL NOT NULL DEFAULT 0"),
                ("technical_rating", "TEXT"),
                ("liquidity_position_score", "REAL"),
                ("risk_lowvol_score", "REAL"),
                ("momentum_score", "REAL"),
                ("momentum_rating", "TEXT"),
                ("momentum_coverage", "REAL"),
                ("balanced_score", "REAL"),
                ("balanced_rating", "TEXT"),
                ("balanced_coverage", "REAL"),
                ("value_score", "REAL"),
                ("value_rating", "TEXT"),
                ("value_coverage", "REAL"),
            ):
                if col_name not in screener_columns:
                    connection.execute(
                        f"ALTER TABLE stock_screener_snapshot ADD COLUMN {col_name} {col_ddl}"
                    )
            connection.execute(
                """CREATE INDEX IF NOT EXISTS idx_screener_momentum_score
                ON stock_screener_snapshot(momentum_score DESC, ts_code ASC)"""
            )
            connection.execute(
                """CREATE INDEX IF NOT EXISTS idx_screener_balanced_score
                ON stock_screener_snapshot(balanced_score DESC, ts_code ASC)"""
            )
            connection.execute(
                """CREATE INDEX IF NOT EXISTS idx_screener_value_score
                ON stock_screener_snapshot(value_score DESC, ts_code ASC)"""
            )
            connection.execute("DROP INDEX IF EXISTS idx_notifications_dedupe_key")
            connection.execute(
                """CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_user_dedupe
                ON notifications(user_id, dedupe_key) WHERE dedupe_key IS NOT NULL"""
            )
            connection.execute(
                """CREATE INDEX IF NOT EXISTS idx_research_runs_user_ts_created
                ON research_runs(user_id, ts_code, created_at DESC)"""
            )
            connection.execute(
                """CREATE INDEX IF NOT EXISTS idx_research_jobs_user_created
                ON research_jobs(user_id, created_at DESC)"""
            )
            connection.execute(
                """CREATE INDEX IF NOT EXISTS idx_notifications_user_unread
                ON notifications(user_id, read_at, created_at DESC)"""
            )
            # Backfill legacy single-user watchlist rows into user_watchlists idempotently.
            connection.execute(
                """INSERT INTO user_watchlists (user_id, ts_code, name, enabled, added_at, notes)
                SELECT ?, ts_code, name, enabled, added_at, notes FROM watchlist WHERE 1 = 1
                ON CONFLICT(user_id, ts_code) DO NOTHING""",
                (DEFAULT_LOCAL_USER_ID,),
            )
            connection.commit()

    @staticmethod
    def _timestamp(value: datetime) -> str:
        return value.isoformat()

    @staticmethod
    def _parse_timestamp(value: str | datetime) -> datetime:
        if isinstance(value, datetime):
            return value
        return datetime.fromisoformat(value)

    def upsert_securities(self, securities: Iterable[Security]) -> int:
        records = list(securities)
        if not records:
            return 0
        now = datetime.now().isoformat()
        with self._connection() as connection:
            connection.executemany(
                """
                INSERT INTO securities (ts_code, name, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET
                    name = excluded.name,
                    updated_at = excluded.updated_at
                """,
                [(item.ts_code, item.name, now) for item in records],
            )
            connection.commit()
        return len(records)

    def upsert_sources(self, sources: Iterable[SourceReference]) -> int:
        records = list(sources)
        if not records:
            return 0
        now = datetime.now().isoformat()
        with self._connection() as connection:
            self._write_sources(connection, records, now)
            connection.commit()
        return len(records)

    def _write_sources(self, connection, records, now):
        connection.executemany(
            """
            INSERT INTO sources (
                source_id, source_type, title, published_at, url, excerpt, stored_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_id) DO UPDATE SET
                source_type = excluded.source_type,
                title = excluded.title,
                published_at = excluded.published_at,
                url = excluded.url,
                excerpt = excluded.excerpt,
                stored_at = excluded.stored_at
            """,
            [
                (
                    item.source_id,
                    item.source_type,
                    item.title,
                    self._timestamp(item.published_at),
                    str(item.url) if item.url else None,
                    item.excerpt,
                    now,
                )
                for item in records
            ],
        )

    def update_source_url(self, source_id: str, url: str) -> bool:
        """Attach one verified public URL to an existing source only."""
        with self._connection() as connection:
            cursor = connection.execute(
                """
                UPDATE sources
                SET url = ?, stored_at = ?
                WHERE source_id = ? AND (url IS NULL OR TRIM(url) = '')
                """,
                (url, datetime.now().isoformat(), source_id),
            )
            connection.commit()
        return cursor.rowcount == 1

    def upsert_daily_bars(self, bars: Iterable[DailyBar]) -> int:
        records = list(bars)
        if not records:
            return 0
        with self._connection() as connection:
            connection.executemany(
                """
                INSERT INTO daily_bars (
                    ts_code, traded_at, open, high, low, close, volume, source_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ts_code, traded_at) DO UPDATE SET
                    open = excluded.open,
                    high = excluded.high,
                    low = excluded.low,
                    close = excluded.close,
                    volume = excluded.volume,
                    source_id = excluded.source_id
                """,
                [
                    (
                        item.ts_code,
                        self._timestamp(item.traded_at),
                        item.open,
                        item.high,
                        item.low,
                        item.close,
                        item.volume,
                        item.source_id,
                    )
                    for item in records
                ],
            )
            connection.commit()
        return len(records)

    def get_intraday_bars(self, ts_code: str, *, period: str, session_date: date) -> list[IntradayBar]:
        if period not in {"1", "5", "15", "30", "60"}:
            raise ValueError("intraday period is invalid")
        with self._connection() as connection:
            known = connection.execute("SELECT 1 FROM securities WHERE ts_code = ?", (ts_code,)).fetchone()
            if known is None:
                raise KeyError(f"unknown security: {ts_code}")
            try:
                rows = connection.execute(
                    """SELECT ts_code, period, traded_at, open, high, low, close, volume, source_id
                    FROM intraday_bars WHERE ts_code = ? AND period = ? AND substr(traded_at, 1, 10) = ?
                    ORDER BY traded_at ASC""",
                    (ts_code, period, session_date.isoformat()),
                ).fetchall()
            except sqlite3.OperationalError as error:
                if "no such table: intraday_bars" not in str(error).lower():
                    raise
                rows = []
        return [IntradayBar(
            ts_code=row["ts_code"], period=row["period"], traded_at=self._parse_timestamp(row["traded_at"]),
            open=row["open"], high=row["high"], low=row["low"], close=row["close"],
            volume=row["volume"], source_id=row["source_id"],
        ) for row in rows]

    def get_latest_intraday_session_date(self, ts_code: str, *, period: str) -> date | None:
        if period not in {"1", "5", "15", "30", "60"}:
            raise ValueError("intraday period is invalid")
        with self._connection() as connection:
            known = connection.execute("SELECT 1 FROM securities WHERE ts_code = ?", (ts_code,)).fetchone()
            if known is None:
                raise KeyError(f"unknown security: {ts_code}")
            try:
                row = connection.execute(
                    """SELECT substr(traded_at, 1, 10) AS session_date FROM intraday_bars
                    WHERE ts_code = ? AND period = ? ORDER BY traded_at DESC LIMIT 1""",
                    (ts_code, period),
                ).fetchone()
            except sqlite3.OperationalError as error:
                if "no such table: intraday_bars" not in str(error).lower():
                    raise
                row = None
        return date.fromisoformat(row["session_date"]) if row is not None else None

    def replace_intraday_bars(self, bars: Sequence[IntradayBar], *, checked_at: datetime) -> int:
        records = list(bars)
        if not records:
            raise ValueError("intraday bars must not be empty")
        identity = {(item.ts_code, item.period, item.traded_at.date()) for item in records}
        if len(identity) != 1:
            raise ValueError("intraday bars must share code, period, and session date")
        ts_code, period, session_date = next(iter(identity))
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    "DELETE FROM intraday_bars WHERE ts_code = ? AND period = ? AND substr(traded_at, 1, 10) = ?",
                    (ts_code, period, session_date.isoformat()),
                )
                connection.executemany(
                    """INSERT INTO intraday_bars (ts_code, period, traded_at, open, high, low, close, volume, source_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [(item.ts_code, item.period, self._timestamp(item.traded_at), item.open, item.high, item.low,
                      item.close, item.volume, item.source_id) for item in records],
                )
                connection.execute(
                    """INSERT INTO intraday_cache_status (ts_code, period, session_date, state, checked_at, as_of, error_code)
                    VALUES (?, ?, ?, 'available', ?, ?, NULL)
                    ON CONFLICT(ts_code, period, session_date) DO UPDATE SET
                    state = 'available', checked_at = excluded.checked_at, as_of = excluded.as_of, error_code = NULL""",
                    (ts_code, period, session_date.isoformat(), self._timestamp(checked_at), self._timestamp(records[-1].traded_at)),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return len(records)

    def record_intraday_cache_failure(self, ts_code: str, *, period: str, session_date: date, checked_at: datetime, error_code: str) -> None:
        if period not in {"1", "5", "15", "30", "60"}:
            raise ValueError("intraday period is invalid")
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO intraday_cache_status (ts_code, period, session_date, state, checked_at, as_of, error_code)
                VALUES (?, ?, ?, 'unavailable', ?, NULL, ?)
                ON CONFLICT(ts_code, period, session_date) DO UPDATE SET
                state = 'unavailable', checked_at = excluded.checked_at, error_code = excluded.error_code""",
                (ts_code, period, session_date.isoformat(), self._timestamp(checked_at), self._safe_error_code(error_code) or "provider_request_failed"),
            )
            connection.commit()

    def get_intraday_cache_status(self, ts_code: str, *, period: str, session_date: date) -> IntradayCacheStatus:
        with self._connection() as connection:
            try:
                row = connection.execute(
                    "SELECT state, checked_at, as_of, error_code FROM intraday_cache_status WHERE ts_code = ? AND period = ? AND session_date = ?",
                    (ts_code, period, session_date.isoformat()),
                ).fetchone()
            except sqlite3.OperationalError as error:
                if "no such table: intraday_cache_status" not in str(error).lower():
                    raise
                row = None
        if row is None:
            return IntradayCacheStatus("data_missing", ts_code, period, session_date.isoformat(), None, None, None)
        return IntradayCacheStatus(
            row["state"], ts_code, period, session_date.isoformat(), self._parse_timestamp(row["checked_at"]),
            self._parse_timestamp(row["as_of"]) if row["as_of"] else None, row["error_code"],
        )

    def list_securities(self) -> list[Security]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT ts_code, name FROM securities ORDER BY ts_code"
            ).fetchall()
        return [Security(ts_code=row["ts_code"], name=row["name"]) for row in rows]

    # --- CSI 300 universe ------------------------------------------------
    def replace_csi300_constituents(
        self, constituents: Sequence[Csi300Constituent], *, source: SourceReference, synced_at: datetime,
    ) -> None:
        """Atomically retain one complete, source-backed 300-member directory."""

        records = list(constituents)
        codes = [item.ts_code for item in records]
        if len(records) != 300:
            raise ValueError("CSI 300 directory must contain exactly 300 members")
        if len(set(codes)) != 300:
            raise ValueError("CSI 300 directory must contain exactly 300 unique members")
        if source.source_type != "market":
            raise ValueError("CSI 300 directory source must be a market source")
        if any(item.source_id != source.source_id for item in records):
            raise ValueError("CSI 300 directory source identity is inconsistent")
        as_of = max(item.as_of for item in records)
        stored_at = datetime.now().isoformat()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute(
                    """INSERT INTO sources (source_id, source_type, title, published_at, url, excerpt, stored_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(source_id) DO UPDATE SET source_type=excluded.source_type,
                    title=excluded.title, published_at=excluded.published_at, url=excluded.url,
                    excerpt=excluded.excerpt, stored_at=excluded.stored_at""",
                    (source.source_id, source.source_type, source.title, self._timestamp(source.published_at),
                     str(source.url) if source.url else None, source.excerpt, stored_at),
                )
                connection.executemany(
                    """INSERT INTO securities (ts_code, name, updated_at) VALUES (?, ?, ?)
                    ON CONFLICT(ts_code) DO UPDATE SET name=excluded.name, updated_at=excluded.updated_at""",
                    [(item.ts_code, item.name, self._timestamp(synced_at)) for item in records],
                )
                connection.execute("DELETE FROM csi300_constituents")
                connection.executemany(
                    """INSERT INTO csi300_constituents (ts_code, name, as_of, source_id, synced_at)
                    VALUES (?, ?, ?, ?, ?)""",
                    [(item.ts_code, item.name, self._timestamp(item.as_of), item.source_id,
                      self._timestamp(synced_at)) for item in records],
                )
                connection.execute(
                    """INSERT INTO csi300_universe_status
                    (status_id, status, checked_at, as_of, source_id, error_code)
                    VALUES (1, 'available', ?, ?, ?, NULL)
                    ON CONFLICT(status_id) DO UPDATE SET status='available', checked_at=excluded.checked_at,
                    as_of=excluded.as_of, source_id=excluded.source_id, error_code=NULL""",
                    (self._timestamp(synced_at), self._timestamp(as_of), source.source_id),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def list_csi300_constituents(self) -> list[Csi300Constituent]:
        with self._connection() as connection:
            try:
                rows = connection.execute(
                    "SELECT ts_code, name, as_of, source_id FROM csi300_constituents ORDER BY ts_code"
                ).fetchall()
            except sqlite3.OperationalError as error:
                if "no such table: csi300_constituents" not in str(error).lower():
                    raise
                rows = []
        return [Csi300Constituent(
            ts_code=row["ts_code"], name=row["name"],
            as_of=self._parse_timestamp(row["as_of"]), source_id=row["source_id"],
        ) for row in rows]

    def record_csi300_universe_failure(self, *, error_code: str, checked_at: datetime) -> None:
        try:
            safe_error = self._safe_error_code(error_code) or "provider_request_failed"
        except ValueError:
            safe_error = "provider_request_failed"
        if safe_error not in {"provider_request_failed", "invalid_response", "provider_unavailable"}:
            safe_error = "provider_request_failed"
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO csi300_universe_status
                (status_id, status, checked_at, as_of, source_id, error_code)
                VALUES (1, 'unavailable', ?, NULL, NULL, ?)
                ON CONFLICT(status_id) DO UPDATE SET status='unavailable', checked_at=excluded.checked_at,
                error_code=excluded.error_code""",
                (self._timestamp(checked_at), safe_error),
            )
            connection.commit()

    def get_csi300_universe_status(self) -> Csi300UniverseStatus:
        with self._connection() as connection:
            try:
                row = connection.execute(
                    "SELECT status, checked_at, as_of, source_id, error_code FROM csi300_universe_status WHERE status_id=1"
                ).fetchone()
                count = int(connection.execute("SELECT COUNT(*) AS total FROM csi300_constituents").fetchone()["total"])
            except sqlite3.OperationalError as error:
                if "no such table" not in str(error).lower():
                    raise
                row = None
                count = 0
        if row is None:
            return Csi300UniverseStatus("data_missing", None, None, None, count, None)
        return Csi300UniverseStatus(
            row["status"], self._parse_timestamp(row["checked_at"]),
            self._parse_timestamp(row["as_of"]) if row["as_of"] else None,
            row["source_id"], count, row["error_code"],
        )

    # --- CSI 300 research-cache refresh ledger -------------------------
    @staticmethod
    def _csi300_cache_refresh_run_from_row(row: sqlite3.Row) -> Csi300CacheRefreshRun:
        return Csi300CacheRefreshRun(
            run_id=row["run_id"],
            universe_source_id=row["universe_source_id"],
            universe_snapshot_hash=row["universe_snapshot_hash"],
            member_count=int(row["member_count"]),
            total_count=(
                int(row["total_count"])
                if "total_count" in row.keys()
                else int(row["member_count"])
            ),
            status=row["status"],
            succeeded_count=int(row["succeeded_count"]),
            partial_count=int(row["partial_count"]),
            failed_count=int(row["failed_count"]),
            skipped_count=int(row["skipped_count"]),
            created_at=SQLiteRepository._parse_timestamp(row["created_at"]),
            started_at=(
                SQLiteRepository._parse_timestamp(row["started_at"])
                if row["started_at"] else None
            ),
            completed_at=(
                SQLiteRepository._parse_timestamp(row["completed_at"])
                if row["completed_at"] else None
            ),
            updated_at=SQLiteRepository._parse_timestamp(row["updated_at"]),
            lease_owner=row["lease_owner"],
            lease_expires_at=(
                SQLiteRepository._parse_timestamp(row["lease_expires_at"])
                if row["lease_expires_at"] else None
            ),
            error_code=row["error_code"],
        )

    @staticmethod
    def _csi300_cache_refresh_item_from_row(row: sqlite3.Row) -> Csi300CacheRefreshItem:
        return Csi300CacheRefreshItem(
            run_id=row["run_id"],
            ts_code=row["ts_code"],
            name=row["name"],
            status=row["status"],
            attempt_count=int(row["attempt_count"]),
            daily_state=row["daily_state"],
            financial_state=row["financial_state"],
            industry_state=row["industry_state"],
            valuation_state=row["valuation_state"],
            risk_state=row["risk_state"],
            scorecard_recalculated=bool(row["scorecard_recalculated"]),
            error_code=row["error_code"],
            started_at=(
                SQLiteRepository._parse_timestamp(row["started_at"])
                if row["started_at"] else None
            ),
            completed_at=(
                SQLiteRepository._parse_timestamp(row["completed_at"])
                if row["completed_at"] else None
            ),
            updated_at=SQLiteRepository._parse_timestamp(row["updated_at"]),
            lease_owner=row["lease_owner"],
            lease_expires_at=(
                SQLiteRepository._parse_timestamp(row["lease_expires_at"])
                if row["lease_expires_at"] else None
            ),
        )

    @staticmethod
    def _validate_csi300_cache_refresh_identity(
        run_id: str, universe_source_id: str, universe_snapshot_hash: str
    ) -> None:
        for label, value in (
            ("run_id", run_id),
            ("universe_source_id", universe_source_id),
        ):
            if (
                not isinstance(value, str)
                or not re.fullmatch(r"[A-Za-z0-9_.-]{1,200}", value)
            ):
                raise ValueError(f"{label} must be a short safe identifier")
        if not re.fullmatch(r"[a-f0-9]{64}", universe_snapshot_hash):
            raise ValueError("universe_snapshot_hash must be a lowercase SHA-256 digest")

    @staticmethod
    def _validate_lease_owner(lease_owner: str) -> str:
        if (
            not isinstance(lease_owner, str)
            or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,80}", lease_owner)
        ):
            raise ValueError("lease_owner must be a short safe identifier")
        return lease_owner

    def create_csi300_cache_refresh_run(
        self,
        run_id: str,
        members: Sequence[Csi300Constituent],
        universe_source_id: str,
        universe_snapshot_hash: str,
        created_at: datetime,
    ) -> Csi300CacheRefreshRun:
        """Atomically freeze one verified 300-member refresh run.

        Member validation happens before the active-run lookup so malformed
        requests can never be hidden by an already queued job.
        """

        self._validate_csi300_cache_refresh_identity(
            run_id, universe_source_id, universe_snapshot_hash
        )
        records = list(members)
        if len(records) != 300:
            raise ValueError("CSI 300 cache refresh requires exactly 300 members")
        if any(not isinstance(item, Csi300Constituent) for item in records):
            raise ValueError("CSI 300 cache refresh members must be verified constituents")
        codes = [item.ts_code for item in records]
        if len(set(codes)) != 300:
            raise ValueError("CSI 300 cache refresh requires 300 unique members")
        if any(item.source_id != universe_source_id for item in records):
            raise ValueError("CSI 300 cache refresh member source is inconsistent")

        timestamp = self._timestamp(created_at)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                active = connection.execute(
                    """SELECT * FROM csi300_cache_refresh_runs
                    WHERE status IN ('queued', 'running')
                    ORDER BY created_at ASC, run_id ASC LIMIT 1"""
                ).fetchone()
                if active is not None:
                    connection.commit()
                    return self._csi300_cache_refresh_run_from_row(active)
                connection.execute(
                    """INSERT INTO csi300_cache_refresh_runs (
                        run_id, universe_source_id, universe_snapshot_hash, member_count, total_count,
                        status, succeeded_count, partial_count, failed_count, skipped_count,
                        created_at, started_at, completed_at, updated_at,
                        lease_owner, lease_expires_at, error_code
                    ) VALUES (?, ?, ?, 300, 300, 'queued', 0, 0, 0, 0, ?, NULL, NULL, ?, NULL, NULL, NULL)""",
                    (run_id, universe_source_id, universe_snapshot_hash, timestamp, timestamp),
                )
                connection.executemany(
                    """INSERT INTO csi300_cache_refresh_items (
                        run_id, ts_code, name, status, attempt_count,
                        daily_state, financial_state, industry_state, valuation_state, risk_state,
                        scorecard_recalculated, error_code, started_at, completed_at, updated_at,
                        lease_owner, lease_expires_at
                    ) VALUES (?, ?, ?, 'pending', 0, 'pending', 'pending', 'pending', 'pending',
                        'pending', 0, NULL, NULL, NULL, ?, NULL, NULL)""",
                    [(run_id, item.ts_code, item.name, timestamp) for item in records],
                )
                row = connection.execute(
                    "SELECT * FROM csi300_cache_refresh_runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return self._csi300_cache_refresh_run_from_row(row)

    def get_csi300_cache_refresh_run(self, run_id: str) -> Csi300CacheRefreshRun | None:
        with self._connection() as connection:
            try:
                row = connection.execute(
                    "SELECT * FROM csi300_cache_refresh_runs WHERE run_id = ?", (run_id,)
                ).fetchone()
            except sqlite3.OperationalError as error:
                if "no such table: csi300_cache_refresh_runs" not in str(error).lower():
                    raise
                row = None
        return self._csi300_cache_refresh_run_from_row(row) if row is not None else None

    def get_latest_csi300_cache_refresh_run(self) -> Csi300CacheRefreshRun | None:
        with self._connection() as connection:
            try:
                row = connection.execute(
                    """SELECT * FROM csi300_cache_refresh_runs
                    ORDER BY created_at DESC, run_id DESC LIMIT 1"""
                ).fetchone()
            except sqlite3.OperationalError as error:
                if "no such table: csi300_cache_refresh_runs" not in str(error).lower():
                    raise
                row = None
        return self._csi300_cache_refresh_run_from_row(row) if row is not None else None

    def list_csi300_cache_refresh_items(self, run_id: str) -> list[Csi300CacheRefreshItem]:
        with self._connection() as connection:
            try:
                rows = connection.execute(
                    """SELECT * FROM csi300_cache_refresh_items
                    WHERE run_id = ? ORDER BY ts_code ASC""",
                    (run_id,),
                ).fetchall()
            except sqlite3.OperationalError as error:
                if "no such table: csi300_cache_refresh_items" not in str(error).lower():
                    raise
                rows = []
        return [self._csi300_cache_refresh_item_from_row(row) for row in rows]

    def claim_next_csi300_cache_refresh_item(
        self,
        run_id: str,
        lease_owner: str,
        now: datetime,
        lease_seconds: int,
    ) -> Csi300CacheRefreshItem | None:
        """Atomically lease one pending item without contacting a provider."""

        lease_owner = self._validate_lease_owner(lease_owner)
        if (
            not isinstance(lease_seconds, int)
            or isinstance(lease_seconds, bool)
            or lease_seconds <= 0
        ):
            raise ValueError("lease_seconds must be a positive integer")
        now_text = self._timestamp(now)
        expires_text = self._timestamp(now + timedelta(seconds=lease_seconds))
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                run = connection.execute(
                    "SELECT * FROM csi300_cache_refresh_runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                if run is None:
                    connection.commit()
                    return None
                if run["status"] not in {"queued", "running"}:
                    connection.commit()
                    return None
                pending = connection.execute(
                    """SELECT ts_code FROM csi300_cache_refresh_items
                    WHERE run_id = ? AND status = 'pending'
                    ORDER BY ts_code ASC LIMIT 1""",
                    (run_id,),
                ).fetchone()
                if pending is None:
                    connection.commit()
                    return None
                cursor = connection.execute(
                    """UPDATE csi300_cache_refresh_items SET
                        status = 'running', attempt_count = attempt_count + 1,
                        started_at = ?, completed_at = NULL, updated_at = ?,
                        lease_owner = ?, lease_expires_at = ?, error_code = NULL
                    WHERE run_id = ? AND ts_code = ? AND status = 'pending'""",
                    (
                        now_text, now_text, lease_owner, expires_text,
                        run_id, pending["ts_code"],
                    ),
                )
                if cursor.rowcount != 1:
                    connection.rollback()
                    return None
                connection.execute(
                    """UPDATE csi300_cache_refresh_runs SET
                        status = 'running', started_at = COALESCE(started_at, ?),
                        updated_at = ?, lease_owner = ?, lease_expires_at = ?, error_code = NULL
                    WHERE run_id = ? AND status IN ('queued', 'running')""",
                    (now_text, now_text, lease_owner, expires_text, run_id),
                )
                row = connection.execute(
                    """SELECT * FROM csi300_cache_refresh_items
                    WHERE run_id = ? AND ts_code = ?""",
                    (run_id, pending["ts_code"]),
                ).fetchone()
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return self._csi300_cache_refresh_item_from_row(row)

    def finish_csi300_cache_refresh_item(
        self,
        run_id: str,
        ts_code: str,
        status: str,
        domain_states: dict[str, str],
        scorecard_recalculated: bool,
        error_code: str | None,
        completed_at: datetime,
    ) -> Csi300CacheRefreshItem:
        terminal_statuses = {"succeeded", "partial", "failed", "skipped"}
        if status not in terminal_statuses:
            raise ValueError("item status must be succeeded, partial, failed, or skipped")
        expected_domains = {"daily", "financial", "industry", "valuation", "risk"}
        if not isinstance(domain_states, dict) or set(domain_states) != expected_domains:
            raise ValueError("domain states must contain exactly daily, financial, industry, valuation, and risk")
        allowed_domain_states = {
            "pending", "succeeded", "partial", "failed", "skipped",
            "available", "unavailable", "data_missing", "not_applicable",
        }
        if any(value not in allowed_domain_states for value in domain_states.values()):
            raise ValueError("domain states contain an unsupported value")
        if not isinstance(scorecard_recalculated, bool):
            raise ValueError("scorecard_recalculated must be a boolean")
        error_code = self._safe_error_code(error_code)
        if status == "failed" and error_code is None:
            raise ValueError("failed items require an error_code")
        if status in {"succeeded", "skipped"} and error_code is not None:
            raise ValueError("successful or skipped items may not have an error_code")
        completed_text = self._timestamp(completed_at)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                cursor = connection.execute(
                    """UPDATE csi300_cache_refresh_items SET
                        status = ?, daily_state = ?, financial_state = ?, industry_state = ?,
                        valuation_state = ?, risk_state = ?, scorecard_recalculated = ?,
                        error_code = ?, completed_at = ?, updated_at = ?,
                        lease_owner = NULL, lease_expires_at = NULL
                    WHERE run_id = ? AND ts_code = ? AND status = 'running'""",
                    (
                        status, domain_states["daily"], domain_states["financial"],
                        domain_states["industry"], domain_states["valuation"],
                        domain_states["risk"], int(scorecard_recalculated), error_code,
                        completed_text, completed_text, run_id, ts_code,
                    ),
                )
                if cursor.rowcount != 1:
                    raise KeyError(f"unknown or unclaimed CSI 300 cache refresh item: {ts_code}")
                counts = connection.execute(
                    """SELECT
                        SUM(CASE WHEN status = 'succeeded' THEN 1 ELSE 0 END) AS succeeded_count,
                        SUM(CASE WHEN status = 'partial' THEN 1 ELSE 0 END) AS partial_count,
                        SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_count,
                        SUM(CASE WHEN status = 'skipped' THEN 1 ELSE 0 END) AS skipped_count
                    FROM csi300_cache_refresh_items WHERE run_id = ?""",
                    (run_id,),
                ).fetchone()
                connection.execute(
                    """UPDATE csi300_cache_refresh_runs SET
                        succeeded_count = ?, partial_count = ?, failed_count = ?, skipped_count = ?,
                        updated_at = ?
                    WHERE run_id = ?""",
                    (
                        int(counts["succeeded_count"] or 0), int(counts["partial_count"] or 0),
                        int(counts["failed_count"] or 0), int(counts["skipped_count"] or 0),
                        completed_text, run_id,
                    ),
                )
                row = connection.execute(
                    """SELECT * FROM csi300_cache_refresh_items
                    WHERE run_id = ? AND ts_code = ?""",
                    (run_id, ts_code),
                ).fetchone()
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return self._csi300_cache_refresh_item_from_row(row)

    def request_stop_csi300_cache_refresh_run(
        self, run_id: str, stopped_at: datetime
    ) -> Csi300CacheRefreshRun:
        stopped_text = self._timestamp(stopped_at)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM csi300_cache_refresh_runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(f"unknown CSI 300 cache refresh run: {run_id}")
                if row["status"] in {"queued", "running"}:
                    connection.execute(
                        """UPDATE csi300_cache_refresh_runs SET
                            status = 'stopped', completed_at = ?, updated_at = ?,
                            lease_owner = NULL, lease_expires_at = NULL, error_code = NULL
                        WHERE run_id = ? AND status IN ('queued', 'running')""",
                        (stopped_text, stopped_text, run_id),
                    )
                    row = connection.execute(
                        "SELECT * FROM csi300_cache_refresh_runs WHERE run_id = ?", (run_id,)
                    ).fetchone()
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return self._csi300_cache_refresh_run_from_row(row)

    def resume_csi300_cache_refresh_run(
        self,
        run_id: str,
        resumed_at: datetime,
        stale_before: datetime,
    ) -> Csi300CacheRefreshRun:
        resumed_text = self._timestamp(resumed_at)
        stale_text = self._timestamp(stale_before)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM csi300_cache_refresh_runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(f"unknown CSI 300 cache refresh run: {run_id}")
                if row["status"] == "completed":
                    raise ValueError("completed run cannot be resumed")
                if row["status"] not in {"stopped", "partial", "failed", "running"}:
                    raise ValueError("only stopped, partial, failed, or stale running runs can be resumed")
                run_lease_is_live = (
                    row["lease_expires_at"] is not None
                    and row["lease_expires_at"] > stale_text
                )
                live_item = connection.execute(
                    """SELECT 1 FROM csi300_cache_refresh_items
                    WHERE run_id = ? AND status = 'running'
                      AND lease_expires_at IS NOT NULL AND lease_expires_at > ?
                    LIMIT 1""",
                    (run_id, stale_text),
                ).fetchone()
                if run_lease_is_live or live_item is not None:
                    raise Csi300CacheRefreshLeaseActiveError(
                        "CSI 300 refresh has a live lease"
                    )
                connection.execute(
                    """UPDATE csi300_cache_refresh_items SET
                        status = 'pending', updated_at = ?, lease_owner = NULL,
                        lease_expires_at = NULL, completed_at = NULL, error_code = NULL
                    WHERE run_id = ? AND status = 'running'""",
                    (resumed_text, run_id),
                )
                connection.execute(
                    """UPDATE csi300_cache_refresh_runs SET
                        status = 'queued', completed_at = NULL, updated_at = ?,
                        lease_owner = NULL, lease_expires_at = NULL, error_code = NULL
                    WHERE run_id = ?""",
                    (resumed_text, run_id),
                )
                row = connection.execute(
                    "SELECT * FROM csi300_cache_refresh_runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return self._csi300_cache_refresh_run_from_row(row)

    def complete_csi300_cache_refresh_run(
        self, run_id: str, completed_at: datetime
    ) -> Csi300CacheRefreshRun:
        completed_text = self._timestamp(completed_at)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    "SELECT * FROM csi300_cache_refresh_runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                if row is None:
                    raise KeyError(f"unknown CSI 300 cache refresh run: {run_id}")
                counts = connection.execute(
                    """SELECT
                        SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS pending_count,
                        SUM(CASE WHEN status = 'running' THEN 1 ELSE 0 END) AS running_count,
                        SUM(CASE WHEN status = 'succeeded' THEN 1 ELSE 0 END) AS succeeded_count,
                        SUM(CASE WHEN status = 'partial' THEN 1 ELSE 0 END) AS partial_count,
                        SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) AS failed_count,
                        SUM(CASE WHEN status = 'skipped' THEN 1 ELSE 0 END) AS skipped_count
                    FROM csi300_cache_refresh_items WHERE run_id = ?""",
                    (run_id,),
                ).fetchone()
                pending_count = int(counts["pending_count"] or 0)
                running_count = int(counts["running_count"] or 0)
                partial_count = int(counts["partial_count"] or 0)
                failed_count = int(counts["failed_count"] or 0)
                if pending_count or running_count:
                    final_status = "partial"
                    error_code = "unfinished_items"
                elif partial_count or failed_count:
                    final_status = "partial"
                    error_code = "item_failures"
                else:
                    final_status = "completed"
                    error_code = None
                connection.execute(
                    """UPDATE csi300_cache_refresh_runs SET
                        status = ?, succeeded_count = ?, partial_count = ?, failed_count = ?,
                        skipped_count = ?, completed_at = ?, updated_at = ?,
                        lease_owner = NULL, lease_expires_at = NULL, error_code = ?
                    WHERE run_id = ?""",
                    (
                        final_status, int(counts["succeeded_count"] or 0), partial_count,
                        failed_count, int(counts["skipped_count"] or 0), completed_text,
                        completed_text, error_code, run_id,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM csi300_cache_refresh_runs WHERE run_id = ?", (run_id,)
                ).fetchone()
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return self._csi300_cache_refresh_run_from_row(row)

    # --- Searchable stock directory ------------------------------------
    # The full directory is separate from market-data cache.  A stock can be
    # searched and added before its first daily-bar synchronization.
    def upsert_security_directory(self, securities: Iterable[Security]) -> int:
        records = list(securities)
        if not records:
            return 0
        now = datetime.now().isoformat()
        with self._connection() as connection:
            connection.executemany(
                """
                INSERT INTO security_directory (ts_code, name, exchange, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET
                    name = excluded.name,
                    exchange = excluded.exchange,
                    updated_at = excluded.updated_at
                """,
                [
                    (item.ts_code, item.name, item.ts_code.rsplit(".", 1)[1], now)
                    for item in records
                ],
            )
            connection.commit()
        return len(records)

    def list_security_directory(self) -> list[Security]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT ts_code, name FROM security_directory ORDER BY ts_code"
            ).fetchall()
        return [Security(ts_code=row["ts_code"], name=row["name"]) for row in rows]

    def count_security_directory(self) -> int:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM security_directory"
            ).fetchone()
        return int(row["total"])

    # --- User watchlist -------------------------------------------------
    # Watchlist rows intentionally do not reference ``securities``.  A user
    # can add a valid exchange code before the next market-data sync provides
    # its display name to the cache.
    def upsert_watchlist_entry(
        self, entry: WatchlistEntry, *, user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> WatchlistEntry:
        """Create or update one user-managed watchlist entry scoped to ``user_id``."""

        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO user_watchlists (user_id, ts_code, name, enabled, added_at, notes)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, ts_code) DO UPDATE SET
                    name = excluded.name,
                    enabled = excluded.enabled,
                    notes = excluded.notes
                """,
                (
                    user_id,
                    entry.ts_code,
                    entry.name,
                    int(entry.enabled),
                    self._timestamp(entry.added_at),
                    entry.notes,
                ),
            )
            if user_id == DEFAULT_LOCAL_USER_ID:
                connection.execute(
                    """
                    INSERT INTO watchlist (ts_code, name, enabled, added_at, notes)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(ts_code) DO UPDATE SET
                        name = excluded.name,
                        enabled = excluded.enabled,
                        notes = excluded.notes
                    """,
                    (
                        entry.ts_code,
                        entry.name,
                        int(entry.enabled),
                        self._timestamp(entry.added_at),
                        entry.notes,
                    ),
                )
            connection.commit()
        return self.get_watchlist_entry(entry.ts_code, user_id=user_id)

    def get_watchlist_entry(
        self, ts_code: str, *, user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> WatchlistEntry:
        """Return a watchlist entry for ``user_id`` or raise ``KeyError`` when absent."""

        with self._connection() as connection:
            row = connection.execute(
                """SELECT ts_code, name, enabled, added_at, notes
                FROM user_watchlists WHERE user_id = ? AND ts_code = ?""",
                (user_id, ts_code),
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown watchlist security: {ts_code}")
        return self._watchlist_entry_from_row(row)

    def list_watchlist_entries(
        self, *, enabled_only: bool = False, user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> list[WatchlistEntry]:
        """List saved entries for ``user_id`` in stable code order."""

        query = "SELECT ts_code, name, enabled, added_at, notes FROM user_watchlists WHERE user_id = ?"
        parameters: list[object] = [user_id]
        if enabled_only:
            query += " AND enabled = ?"
            parameters.append(1)
        query += " ORDER BY ts_code ASC"
        with self._connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [self._watchlist_entry_from_row(row) for row in rows]

    def set_watchlist_enabled(
        self, ts_code: str, *, enabled: bool, user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> WatchlistEntry:
        """Enable or pause monitoring for ``user_id`` without altering the rest of the entry."""

        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE user_watchlists SET enabled = ? WHERE user_id = ? AND ts_code = ?",
                (int(enabled), user_id, ts_code),
            )
            if user_id == DEFAULT_LOCAL_USER_ID:
                connection.execute(
                    "UPDATE watchlist SET enabled = ? WHERE ts_code = ?",
                    (int(enabled), ts_code),
                )
            connection.commit()
        if cursor.rowcount != 1:
            raise KeyError(f"unknown watchlist security: {ts_code}")
        return self.get_watchlist_entry(ts_code, user_id=user_id)

    def delete_watchlist_entry(
        self, ts_code: str, *, user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> None:
        """Remove a user entry for ``user_id``."""

        with self._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM user_watchlists WHERE user_id = ? AND ts_code = ?",
                (user_id, ts_code),
            )
            if user_id == DEFAULT_LOCAL_USER_ID:
                connection.execute("DELETE FROM watchlist WHERE ts_code = ?", (ts_code,))
            connection.commit()
        if cursor.rowcount != 1:
            raise KeyError(f"unknown watchlist security: {ts_code}")

    @staticmethod
    def _watchlist_entry_from_row(row: sqlite3.Row) -> WatchlistEntry:
        return WatchlistEntry(
            ts_code=row["ts_code"],
            name=row["name"],
            enabled=bool(row["enabled"]),
            added_at=SQLiteRepository._parse_timestamp(row["added_at"]),
            notes=row["notes"],
        )

    # --- Detected signal events ----------------------------------------
    def upsert_signal_events(
        self, events: Iterable[StockEvent], *, origin: str = "cache"
    ) -> int:
        """Persist detected events by stable ``event_id`` without duplication.

        A rerun of a rule may enrich an existing event (for example with a
        newer detection timestamp), so conflicts replace all event payload
        fields while preserving the single primary-key row.
        """

        if origin not in {"cache", "demo", "legacy"}:
            raise ValueError("origin must be cache, demo, or legacy")
        records = list(events)
        if not records:
            return 0
        with self._connection() as connection:
            connection.executemany(
                """
                INSERT INTO signal_events (
                    event_id, ts_code, name, event_type, occurred_at, detected_at,
                    trigger_reason, trigger_value, source_ids_json, metadata_json, origin
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_id) DO UPDATE SET
                    ts_code = excluded.ts_code,
                    name = excluded.name,
                    event_type = excluded.event_type,
                    occurred_at = excluded.occurred_at,
                    detected_at = excluded.detected_at,
                    trigger_reason = excluded.trigger_reason,
                    trigger_value = excluded.trigger_value,
                    source_ids_json = excluded.source_ids_json,
                    metadata_json = excluded.metadata_json,
                    origin = excluded.origin
                """,
                [(*self._signal_event_values(item), origin) for item in records],
            )
            connection.commit()
        return len(records)

    def get_signal_event(self, event_id: str) -> StockEvent:
        """Return one stored event or raise ``KeyError`` if it does not exist."""

        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM signal_events WHERE event_id = ?", (event_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown signal event: {event_id}")
        return self._stock_event_from_row(row)

    def list_signal_events(
        self,
        *,
        ts_code: str | None = None,
        origin: str | None = None,
        limit: int | None = None,
    ) -> list[StockEvent]:
        """Read signal events newest-first, optionally for one security."""

        if limit is not None and limit < 1:
            raise ValueError("limit must be a positive integer")
        query = "SELECT * FROM signal_events"
        parameters: list[object] = []
        conditions: list[str] = []
        if ts_code is not None:
            conditions.append("ts_code = ?")
            parameters.append(ts_code)
        if origin is not None:
            if origin not in {"cache", "demo", "legacy"}:
                raise ValueError("origin must be cache, demo, or legacy")
            conditions.append("origin = ?")
            parameters.append(origin)
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY occurred_at DESC, event_id DESC"
        if limit is not None:
            query += " LIMIT ?"
            parameters.append(limit)
        with self._connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [self._stock_event_from_row(row) for row in rows]

    def save_signal_rule_config(self, config: SignalRuleConfig) -> SignalRuleConfig:
        """Persist the single active deterministic-rule configuration."""

        with self._connection() as connection:
            connection.execute(
                """INSERT INTO signal_rule_config (config_id, config_json, updated_at)
                VALUES (1, ?, ?)
                ON CONFLICT(config_id) DO UPDATE SET
                    config_json = excluded.config_json,
                    updated_at = excluded.updated_at""",
                (config.model_dump_json(), datetime.now().isoformat()),
            )
            connection.commit()
        return config

    def load_signal_rule_config(self) -> SignalRuleConfig:
        """Load the active configuration or return validated defaults."""

        with self._connection() as connection:
            row = connection.execute(
                "SELECT config_json FROM signal_rule_config WHERE config_id = 1"
            ).fetchone()
        return (
            SignalRuleConfig.model_validate_json(row["config_json"])
            if row is not None
            else SignalRuleConfig()
        )

    # --- Research snapshots, scorecards, and notifications -----------------
    # The JSON records preserve the exact policy output that an LLM later sees;
    # database columns are only the indexed fields required for lookups.
    def save_financial_snapshot(self, ts_code: str, snapshot: FinancialSnapshot) -> None:
        if snapshot.source_id == "":
            raise ValueError("financial snapshot requires a source ID")
        self._assert_sources_exist([snapshot.source_id])
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO financial_snapshots (ts_code, snapshot_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET snapshot_json = excluded.snapshot_json,
                    updated_at = excluded.updated_at""",
                (ts_code, snapshot.model_dump_json(), datetime.now().isoformat()),
            )
            connection.commit()

    def persist_financial_refresh(
        self,
        ts_code: str,
        snapshot: FinancialSnapshot,
        source: SourceReference,
        status: SourceStatus,
    ) -> None:
        """Atomically persist one successful source, snapshot, and endpoint status."""

        if snapshot.source_id != source.source_id or status.source_ids != (source.source_id,):
            raise ValueError("financial refresh source IDs are inconsistent")
        now = datetime.now().isoformat()
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO sources (source_id, source_type, title, published_at, url, excerpt, stored_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_id) DO UPDATE SET source_type=excluded.source_type,
                    title=excluded.title, published_at=excluded.published_at,
                    url=excluded.url, excerpt=excluded.excerpt, stored_at=excluded.stored_at""",
                (source.source_id, source.source_type, source.title, self._timestamp(source.published_at),
                 str(source.url) if source.url else None, source.excerpt, now),
            )
            connection.execute(
                """INSERT INTO financial_snapshots (ts_code, snapshot_json, updated_at)
                VALUES (?, ?, ?) ON CONFLICT(ts_code) DO UPDATE SET
                    snapshot_json=excluded.snapshot_json, updated_at=excluded.updated_at""",
                (ts_code, snapshot.model_dump_json(), now),
            )
            connection.execute(
                """INSERT INTO source_statuses (ts_code, domain, provider, endpoint, status_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(ts_code, domain, provider, endpoint) DO UPDATE SET
                    status_json=excluded.status_json, updated_at=excluded.updated_at""",
                (status.ts_code, status.domain.value, status.provider, status.endpoint, status.model_dump_json(), now),
            )
            connection.commit()

    def get_financial_snapshot(self, ts_code: str) -> FinancialSnapshot | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT snapshot_json FROM financial_snapshots WHERE ts_code = ?", (ts_code,)
            ).fetchone()
        return FinancialSnapshot.model_validate_json(row["snapshot_json"]) if row else None

    def save_industry_profile(self, profile: IndustryProfile) -> None:
        self._assert_sources_exist([profile.source_id])
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO industry_profiles (ts_code, profile_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET profile_json = excluded.profile_json,
                    updated_at = excluded.updated_at""",
                (profile.ts_code, profile.model_dump_json(), datetime.now().isoformat()),
            )
            connection.commit()

    def get_industry_profile(self, ts_code: str) -> IndustryProfile | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT profile_json FROM industry_profiles WHERE ts_code = ?", (ts_code,)
            ).fetchone()
        return IndustryProfile.model_validate_json(row["profile_json"]) if row else None

    def list_verified_industry_profiles(self) -> list[IndustryProfile]:
        """Return only source-backed industry classifications kept in SQLite.

        This deliberately reads the industry evidence store, rather than any
        watchlist metadata.  A user-supplied watchlist name is never evidence
        for an issuer's industry or for a peer comparison.
        """

        with self._connection() as connection:
            rows = connection.execute(
                "SELECT profile_json FROM industry_profiles ORDER BY ts_code"
            ).fetchall()
            known_source_ids = {
                row["source_id"] for row in connection.execute("SELECT source_id FROM sources")
            }
        return [
            profile
            for row in rows
            for profile in (IndustryProfile.model_validate_json(row["profile_json"]),)
            if profile.source_verified and profile.source_id in known_source_ids
        ]

    def save_peer_industry_profile(self, profile: IndustryProfile) -> None:
        """Persist the canonical taxonomy used only for peer comparisons."""

        self._assert_sources_exist([profile.source_id])
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO peer_industry_profiles (ts_code, profile_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET profile_json = excluded.profile_json,
                    updated_at = excluded.updated_at""",
                (profile.ts_code, profile.model_dump_json(), datetime.now().isoformat()),
            )
            connection.commit()

    def get_peer_industry_profile(self, ts_code: str) -> IndustryProfile | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT profile_json FROM peer_industry_profiles WHERE ts_code = ?", (ts_code,)
            ).fetchone()
        return IndustryProfile.model_validate_json(row["profile_json"]) if row else None

    def list_verified_peer_industry_profiles(self) -> list[IndustryProfile]:
        """Return one source-consistent taxonomy universe for valuation peers."""

        with self._connection() as connection:
            rows = connection.execute(
                "SELECT profile_json FROM peer_industry_profiles ORDER BY ts_code"
            ).fetchall()
            known_source_ids = {
                row["source_id"] for row in connection.execute("SELECT source_id FROM sources")
            }
        return [
            profile
            for row in rows
            for profile in (IndustryProfile.model_validate_json(row["profile_json"]),)
            if profile.source_verified and profile.source_id in known_source_ids
        ]

    def _assert_sources_exist(self, source_ids: Sequence[str]) -> None:
        ids = list(dict.fromkeys(source_ids))
        if not ids:
            return
        with self._connection() as connection:
            placeholders = ", ".join("?" for _ in ids)
            rows = connection.execute(
                f"SELECT source_id FROM sources WHERE source_id IN ({placeholders})", ids
            ).fetchall()
        known = {row["source_id"] for row in rows}
        missing = [source_id for source_id in ids if source_id not in known]
        if missing:
            raise ValueError("unresolvable source IDs: " + ", ".join(missing))

    def save_valuation_snapshot(self, snapshot: ValuationSnapshot) -> None:
        self._assert_sources_exist(snapshot.source_ids)
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO valuation_snapshots (ts_code, snapshot_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET snapshot_json = excluded.snapshot_json,
                    updated_at = excluded.updated_at""",
                (snapshot.ts_code, snapshot.model_dump_json(), datetime.now().isoformat()),
            )
            connection.commit()

    def get_valuation_snapshot(self, ts_code: str) -> ValuationSnapshot | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT snapshot_json FROM valuation_snapshots WHERE ts_code = ?", (ts_code,)
            ).fetchone()
        return ValuationSnapshot.model_validate_json(row["snapshot_json"]) if row else None

    def has_resolvable_sources(self, source_ids: Sequence[str]) -> bool:
        """Whether every cited source ID still resolves in the local audit store."""

        ids = list(dict.fromkeys(source_ids))
        if not ids:
            return False
        with self._connection() as connection:
            placeholders = ", ".join("?" for _ in ids)
            count = connection.execute(
                f"SELECT COUNT(*) AS count FROM sources WHERE source_id IN ({placeholders})", ids
            ).fetchone()["count"]
        return count == len(ids)

    def save_source_status(self, status: SourceStatus) -> None:
        self._assert_sources_exist(status.source_ids)
        with self._connection() as connection:
            self._write_status(connection, status)
            connection.commit()

    def _write_status(self, connection, status):
        connection.execute(
            """INSERT INTO source_statuses (
                ts_code, domain, provider, endpoint, status_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(ts_code, domain, provider, endpoint) DO UPDATE SET
                status_json = excluded.status_json, updated_at = excluded.updated_at""",
            (
                status.ts_code, status.domain.value, status.provider, status.endpoint,
                status.model_dump_json(), datetime.now().isoformat(),
            ),
        )

    def list_source_statuses(self, ts_code: str) -> list[SourceStatus]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT status_json FROM source_statuses WHERE ts_code = ? ORDER BY domain, provider, endpoint",
                (ts_code,),
            ).fetchall()
        return [SourceStatus.model_validate_json(row["status_json"]) for row in rows]

    def upsert_verified_events(self, events: Iterable[VerifiedEvent]) -> int:
        records = list(events)
        self._assert_sources_exist([item.source_id for item in records])
        if not records:
            return 0
        with self._connection() as connection:
            self._write_events(connection, records)
            connection.commit()
        return len(records)

    def _write_events(self, connection, records):
        connection.executemany(
            """INSERT INTO verified_events (
                event_id, ts_code, kind, occurred_at, source_id, event_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(event_id) DO UPDATE SET kind = excluded.kind,
                occurred_at = excluded.occurred_at, source_id = excluded.source_id,
                event_json = excluded.event_json, updated_at = excluded.updated_at""",
            [
                (item.event_id, item.ts_code, item.kind, self._timestamp(item.occurred_at),
                 item.source_id, item.model_dump_json(), datetime.now().isoformat())
                for item in records
            ],
        )

    def save_event_batch(self, sources, events, status: SourceStatus) -> None:
        """Publish only a complete provider result, including its source audit."""
        records = tuple(events)
        sources = tuple(sources)
        ids = {s.source_id for s in sources}
        if (any(e.ts_code != status.ts_code or e.source_id not in ids for e in records)
                or not set(status.source_ids) <= ids):
            raise ValueError("Event batch is outside its source scope")
        with self._connection() as connection:
            if sources:
                self._write_sources(connection, sources, datetime.now().isoformat())
            if records:
                self._write_events(connection, records)
            self._write_status(connection, status)
            connection.commit()

    def list_verified_events(self, ts_code: str, *, limit: int = 50) -> list[VerifiedEvent]:
        if limit < 1:
            raise ValueError("limit must be positive")
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT event_json FROM verified_events WHERE ts_code = ?
                ORDER BY occurred_at DESC, event_id DESC LIMIT ?""", (ts_code, limit)
            ).fetchall()
        return [VerifiedEvent.model_validate_json(row["event_json"]) for row in rows]

    def upsert_verified_risk_penalties(
        self,
        ts_code: str,
        penalties: Iterable[VerifiedRiskPenalty],
    ) -> int:
        """Save only source-resolvable, explicitly verified soft-risk facts.

        The risk fact intentionally contains no symbol itself, so the repository
        owns the symbol scope.  Hard risks are saved in ``RiskSnapshot`` and are
        never converted into a second, additive deduction here.
        """

        records = list(penalties)
        self._assert_sources_exist([item.source_id for item in records])
        if not records:
            return 0
        with self._connection() as connection:
            connection.executemany(
                """INSERT INTO verified_risk_penalties (
                    ts_code, code, source_id, penalty_json, updated_at
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(ts_code, code, source_id) DO UPDATE SET
                    penalty_json = excluded.penalty_json,
                    updated_at = excluded.updated_at""",
                [
                    (
                        ts_code,
                        item.code,
                        item.source_id,
                        item.model_dump_json(),
                        datetime.now().isoformat(),
                    )
                    for item in records
                ],
            )
            connection.commit()
        return len(records)

    def list_verified_risk_penalties(self, ts_code: str) -> list[VerifiedRiskPenalty]:
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT penalty_json FROM verified_risk_penalties WHERE ts_code = ?
                ORDER BY code ASC, source_id ASC""",
                (ts_code,),
            ).fetchall()
        records = [VerifiedRiskPenalty.model_validate_json(row["penalty_json"]) for row in rows]
        self._assert_sources_exist([item.source_id for item in records])
        return records

    def save_risk_snapshot(self, snapshot: RiskSnapshot) -> None:
        self._assert_sources_exist(snapshot.source_ids)
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO risk_snapshots (ts_code, snapshot_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET snapshot_json = excluded.snapshot_json,
                    updated_at = excluded.updated_at""",
                (snapshot.ts_code, snapshot.model_dump_json(), datetime.now().isoformat()),
            )
            connection.commit()

    def get_risk_snapshot(self, ts_code: str) -> RiskSnapshot | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT snapshot_json FROM risk_snapshots WHERE ts_code = ?", (ts_code,)
            ).fetchone()
        return RiskSnapshot.model_validate_json(row["snapshot_json"]) if row else None

    def save_scorecards(self, scorecards: Iterable[ResearchScorecard]) -> int:
        records = list(scorecards)
        if not records:
            return 0
        values = self._scorecard_values(records)
        with self._connection() as connection:
            self._insert_scorecards(connection, values)
            connection.commit()
        return len(records)

    def _scorecard_values(self, records: Sequence[ResearchScorecard]) -> list[tuple[object, ...]]:
        """Validate scorecard provenance and render the rows for one write unit."""

        causal_source_ids: list[str] = []
        for item in records:
            causal_source_ids.extend(item.source_ids)
            causal_source_ids.extend(item.risk_penalty_source_ids)
            causal_source_ids.extend(flag.source_id for flag in item.hard_risk_flags)
            for detail in item.factor_details.values():
                factor_source_ids = detail.get("source_ids")
                if isinstance(factor_source_ids, str):
                    causal_source_ids.append(factor_source_ids)
                elif isinstance(factor_source_ids, Sequence):
                    causal_source_ids.extend(factor_source_ids)
        self._assert_sources_exist(causal_source_ids)
        now = datetime.now().isoformat()
        values: list[tuple[object, ...]] = []
        for item in records:
            scorecard_id = f"scorecard-{item.ts_code}-{item.as_of:%Y%m%d%H%M%S}-{item.style.value}"
            values.append((
                scorecard_id, item.ts_code, self._timestamp(item.as_of), item.style.value,
                item.model_dump_json(), now,
            ))
        return values

    @staticmethod
    def _insert_scorecards(connection: sqlite3.Connection, values: Sequence[tuple[object, ...]]) -> None:
        if not values:
            return
        connection.executemany(
            """INSERT INTO research_scorecards (
                scorecard_id, ts_code, as_of, style, scorecard_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(ts_code, as_of, style) DO UPDATE SET
                scorecard_json = excluded.scorecard_json, created_at = excluded.created_at""",
            values,
        )

    @staticmethod
    def _validate_notification(notification: Notification) -> None:
        if notification.dedupe_key is not None and (
            not notification.dedupe_key or len(notification.dedupe_key) > 256
        ):
            raise ValueError("dedupe_key must be a non-empty string up to 256 characters")

    def _insert_notification(
        self, connection: Any, notification: Notification,
    ) -> Notification:
        """Insert one pre-built notification without committing the current transaction."""

        self._validate_notification(notification)
        if notification.dedupe_key is not None:
            cursor = connection.execute(
                """INSERT INTO notifications (
                    notification_id, user_id, ts_code, category, title, body, created_at, read_at, dedupe_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)
                ON CONFLICT(user_id, dedupe_key) WHERE dedupe_key IS NOT NULL DO NOTHING""",
                (
                    notification.notification_id, notification.user_id, notification.ts_code,
                    notification.category, notification.title, notification.body,
                    self._timestamp(notification.created_at), notification.dedupe_key,
                ),
            )
        else:
            cursor = connection.execute(
                """INSERT INTO notifications (
                    notification_id, user_id, ts_code, category, title, body, created_at, read_at, dedupe_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL)""",
                (
                    notification.notification_id, notification.user_id, notification.ts_code,
                    notification.category, notification.title, notification.body,
                    self._timestamp(notification.created_at),
                ),
            )
        if notification.dedupe_key is None or cursor.rowcount == 1:
            return notification
        row = connection.execute(
            "SELECT * FROM notifications WHERE user_id = ? AND dedupe_key = ?",
            (notification.user_id, notification.dedupe_key),
        ).fetchone()
        if row is None:  # defensive: a malformed legacy index must not masquerade as success
            raise RuntimeError("notification dedupe conflict has no stored notification")
        return self._notification_from_row(row, created=False)

    def save_scorecards_and_notifications(
        self,
        scorecards: Iterable[ResearchScorecard],
        notifications: Iterable[Notification],
    ) -> int:
        """Atomically persist one scan's scorecards and notification intents.

        A cache-scan retry must recompute its original candidate/rating/risk
        intents when delivery fails.  Therefore scorecards and their derived
        notifications deliberately share one SQLite transaction: an insertion
        error rolls back every scorecard update and every earlier notification
        insertion from this call.  The return value counts only newly-created,
        deduplicated notification rows.
        """

        records = list(scorecards)
        intents = list(notifications)
        values = self._scorecard_values(records) if records else []
        for notification in intents:
            self._validate_notification(notification)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                self._insert_scorecards(connection, values)
                created = sum(
                    int(self._insert_notification(connection, notification).created)
                    for notification in intents
                )
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return created

    def list_latest_scorecards(self, *, limit: int | None = None) -> list[ResearchScorecard]:
        if limit is not None and limit < 1:
            raise ValueError("limit must be a positive integer")
        query = """
            SELECT scorecard_json FROM research_scorecards AS card
            WHERE created_at = (
                SELECT MAX(inner_card.created_at) FROM research_scorecards AS inner_card
                WHERE inner_card.ts_code = card.ts_code AND inner_card.style = card.style
            )
            ORDER BY as_of DESC, ts_code ASC
        """
        parameters: list[object] = []
        if limit is not None:
            query += " LIMIT ?"
            parameters.append(limit)
        with self._connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [ResearchScorecard.model_validate_json(row["scorecard_json"]) for row in rows]

    def get_latest_scorecard(self, ts_code: str) -> ResearchScorecard | None:
        """Fast single-stock indexed lookup for the latest persisted scorecard."""

        with self._connection() as connection:
            row = connection.execute(
                """SELECT scorecard_json FROM research_scorecards
                WHERE ts_code = ?
                ORDER BY created_at DESC, as_of DESC
                LIMIT 1""",
                (ts_code,),
            ).fetchone()
        return ResearchScorecard.model_validate_json(row["scorecard_json"]) if row else None

    def get_sources_map(self, source_ids: Sequence[str]) -> dict[str, SourceReference]:
        """Resolve all existing source rows for the given IDs in chunked IN queries."""

        unique = list(dict.fromkeys(item for item in source_ids if item))
        if not unique:
            return {}
        found: dict[str, SourceReference] = {}
        with self._connection() as connection:
            for offset in range(0, len(unique), 500):
                chunk = unique[offset:offset + 500]
                placeholders = ", ".join("?" for _ in chunk)
                rows = connection.execute(
                    f"""SELECT source_id, source_type, title, published_at, url, excerpt
                    FROM sources WHERE source_id IN ({placeholders})""",
                    chunk,
                ).fetchall()
                for row in rows:
                    found[row["source_id"]] = SourceReference(
                        source_id=row["source_id"],
                        source_type=row["source_type"],
                        title=row["title"],
                        published_at=self._parse_timestamp(row["published_at"]),
                        url=row["url"],
                        excerpt=row["excerpt"] or "",
                    )
        return found

    def save_research_run(
        self,
        brief: ResearchBrief,
        *,
        model_name: str,
        prompt_version: str = "tradingagents-lite-v1",
        scorecard_id: str | None = None,
        user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> str:
        run_id = uuid.uuid4().hex
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO research_runs (
                    run_id, user_id, ts_code, scorecard_id, model_name, prompt_version, brief_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run_id, user_id, brief.event.ts_code, scorecard_id, model_name, prompt_version,
                    brief.model_dump_json(), self._timestamp(brief.generated_at),
                ),
            )
            connection.commit()
        return run_id

    @staticmethod
    def _scorecard_id_for(scorecard: ResearchScorecard) -> str:
        return (
            f"scorecard-{scorecard.ts_code}-{scorecard.as_of:%Y%m%d%H%M%S}-"
            f"{scorecard.style.value}"
        )

    @staticmethod
    def _source_ids_cited_by_brief(brief: ResearchBrief) -> set[str]:
        source_ids = set(brief.event.source_ids)
        for assessment in brief.assessments:
            source_ids.update(assessment.evidence_ids)
            for claim in assessment.claim_evidence:
                source_ids.update(claim.evidence_ids)
        return source_ids

    @classmethod
    def _snapshot_from_context(
        cls, brief: ResearchBrief, context: Any
    ) -> ResearchRunInputSnapshot:
        """Validate a brief only against its frozen context before writing."""

        required = (
            "scorecard_id", "scorecard_snapshot", "scorecard_source", "event", "sources",
            "resolved_source_ids", "unresolved_source_ids", "data_gaps",
        )
        if any(not hasattr(context, name) for name in required):
            raise ValueError("research context is missing immutable snapshot fields")
        try:
            scorecard = ResearchScorecard.model_validate_json(context.scorecard_snapshot)
        except (TypeError, ValueError) as exc:
            raise ValueError("research context has an invalid scorecard snapshot") from exc
        if context.scorecard_id != cls._scorecard_id_for(scorecard):
            raise ValueError("research context scorecard identity does not match its snapshot")
        if brief.event.model_dump(mode="json") != context.event.model_dump(mode="json"):
            raise ValueError("research brief event does not match its frozen context event")
        try:
            scorecard_source = SourceReference.model_validate(context.scorecard_source)
            sources = tuple(SourceReference.model_validate(item) for item in tuple(context.sources))
        except (TypeError, ValueError) as exc:
            raise ValueError("research context has an invalid snapshot source") from exc
        source_ids = tuple(item.source_id for item in sources)
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("research context snapshot sources must be unique")
        expected_derived_id = (
            f"derived-scorecard-{scorecard.ts_code}-{scorecard.as_of:%Y%m%d%H%M%S}-"
            f"{scorecard.style.value}"
        )
        if scorecard_source.source_id != expected_derived_id or expected_derived_id not in source_ids:
            raise ValueError("research context snapshot is missing its derived scorecard source")
        snapshot_source_ids = set(source_ids)
        if sources[source_ids.index(expected_derived_id)].model_dump(mode="json") != scorecard_source.model_dump(mode="json"):
            raise ValueError("research context derived source differs from its same-ID snapshot source")
        # The derived source is a deterministic rendering, not caller-provided
        # prose.  Its regeneration performs no I/O and guards the archive from
        # a forged scorecard excerpt with a legitimate-looking source ID.
        from finscope.services.scorecard_research import _derived_scorecard_source

        regenerated_source = _derived_scorecard_source(
            scorecard,
            data_gaps=tuple(context.data_gaps),
            unresolved_source_ids=tuple(context.unresolved_source_ids),
        )
        if scorecard_source.model_dump(mode="json") != regenerated_source.model_dump(mode="json"):
            raise ValueError("research context derived source cannot be regenerated from its frozen facts")
        if not set(context.event.source_ids).issubset(snapshot_source_ids):
            raise ValueError("research context event cites a source missing from its snapshot")
        if not set(context.resolved_source_ids).issubset(snapshot_source_ids):
            raise ValueError("research context resolved source is missing from its snapshot")
        if set(context.resolved_source_ids) & set(context.unresolved_source_ids):
            raise ValueError("research context source cannot be both resolved and unresolved")
        if set(context.unresolved_source_ids) & snapshot_source_ids:
            raise ValueError("research context unresolved source must not have an embedded source record")
        unknown = sorted(cls._source_ids_cited_by_brief(brief) - snapshot_source_ids)
        if unknown:
            raise ValueError("research brief cites a source missing from its snapshot: " + ", ".join(unknown))
        return ResearchRunInputSnapshot(
            scorecard_id=context.scorecard_id, scorecard=scorecard, sources=sources,
            resolved_source_ids=tuple(context.resolved_source_ids),
            unresolved_source_ids=tuple(context.unresolved_source_ids), data_gaps=tuple(context.data_gaps),
        )

    def save_scorecard_research_run(
        self, brief: ResearchBrief, *, context: Any, model_name: str,
        prompt_version: str = "tradingagents-lite-v1",
        user_id: str = DEFAULT_LOCAL_USER_ID,
        job_id: str | None = None,
        quota_reference: str | None = None,
    ) -> str | None:
        """Persist a successful LLM run with frozen scorecard/source inputs."""

        snapshot = self._snapshot_from_context(brief, context)
        run_id = uuid.uuid4().hex
        if job_id is not None and quota_reference is not None:
            raise ValueError("ambiguous_quota_reference")
        with self._quota_transaction() as connection:
            if job_id is not None:
                lock = " FOR UPDATE" if self._dialect == "postgresql" else ""
                job = connection.execute(
                    """SELECT status, quota_state FROM research_jobs
                       WHERE job_id = ? AND user_id = ? AND ts_code = ?""" + lock,
                    (job_id, user_id, brief.event.ts_code),
                ).fetchone()
                if (job is None or job["status"] != "running"
                        or job["quota_state"] not in ("none", "reserved")):
                    return None
            elif quota_reference is not None:
                if not self._sync_quota_in_transaction(connection, user_id, quota_reference, "consume"):
                    return None

            connection.execute(
                """INSERT INTO research_runs (
                    run_id, user_id, ts_code, scorecard_id, model_name, prompt_version, brief_json,
                    input_snapshot_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (run_id, user_id, brief.event.ts_code, snapshot.scorecard_id, model_name, prompt_version,
                 brief.model_dump_json(), snapshot.model_dump_json(), self._timestamp(brief.generated_at)),
            )
            if job_id is not None:
                stamp = self._timestamp(datetime.now())
                connection.execute(
                    """UPDATE research_jobs SET status = 'succeeded', stage = 'completed',
                       run_id = ?, completed_at = ?, updated_at = ? WHERE job_id = ?""",
                    (run_id, stamp, stamp, job_id),
                )
                if job["quota_state"] == "reserved" and not self._settle_job(connection, job_id, "consumed"):
                    raise RuntimeError("quota_settlement_failed")
        return run_id

    @classmethod
    def _research_run_from_row(cls, row: sqlite3.Row) -> ArchivedResearchRun:
        snapshot: ResearchRunInputSnapshot | None = None
        raw_snapshot = row["input_snapshot_json"]
        if raw_snapshot is None:
            snapshot_state: Literal["valid", "legacy_missing", "invalid"] = "legacy_missing"
        else:
            try:
                snapshot = ResearchRunInputSnapshot.model_validate_json(raw_snapshot)
            except (TypeError, ValueError):
                snapshot_state = "invalid"
            else:
                snapshot_state = "valid"
        return ArchivedResearchRun(
            run_id=row["run_id"], ts_code=row["ts_code"], scorecard_id=row["scorecard_id"],
            brief=ResearchBrief.model_validate_json(row["brief_json"]),
            model_name=row["model_name"], prompt_version=row["prompt_version"],
            created_at=cls._parse_timestamp(row["created_at"]), snapshot=snapshot,
            snapshot_state=snapshot_state,
        )

    def list_scorecard_research_runs(
        self, *, ts_code: str | None = None, limit: int = 50,
        user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> list[ArchivedResearchRun]:
        """List history newest-first scoped strictly to ``user_id``."""

        if limit < 1:
            raise ValueError("limit must be positive")
        query = "SELECT * FROM research_runs WHERE user_id = ?"
        parameters: list[object] = [user_id]
        if ts_code is not None:
            query += " AND ts_code = ?"
            parameters.append(ts_code)
        query += " ORDER BY created_at DESC, run_id DESC LIMIT ?"
        parameters.append(limit)
        with self._connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [self._research_run_from_row(row) for row in rows]

    def get_scorecard_research_run(
        self, run_id: str, *, user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> ArchivedResearchRun:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM research_runs WHERE run_id = ? AND user_id = ?",
                (run_id, user_id),
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown research run: {run_id}")
        return self._research_run_from_row(row)

    def delete_scorecard_research_run(
        self, run_id: str, *, user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> None:
        """Delete one research archive owned by ``user_id`` without touching shared facts."""

        with self._connection() as connection:
            cursor = connection.execute(
                "DELETE FROM research_runs WHERE run_id = ? AND user_id = ?",
                (run_id, user_id),
            )
            connection.commit()
        if cursor.rowcount != 1:
            raise KeyError(f"unknown research run: {run_id}")

    @staticmethod
    def _scheduled_scan_key(*, scope: str, style: str, trading_date: str) -> tuple[str, str, str]:
        """Validate the stable, human-readable identity of a scheduled job."""

        if any(not isinstance(value, str) or not value.strip() for value in (scope, style, trading_date)):
            raise ValueError("scope, style, and trading_date must be non-empty strings")
        scope = scope.strip().lower()
        style = style.strip().lower()
        trading_date = trading_date.strip()
        if any(not re.fullmatch(r"[a-z0-9_]+", value) for value in (scope, style)):
            raise ValueError("scope and style must use lowercase letters, digits, or underscores")
        try:
            datetime.strptime(trading_date, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError("trading_date must use YYYY-MM-DD") from exc
        return scope, style, trading_date

    @staticmethod
    def _safe_error_code(error_code: str | None) -> str | None:
        """Keep provider details out of a durable scan ledger."""

        if error_code is None:
            return None
        if (
            not isinstance(error_code, str)
            or not error_code
            or len(error_code) > 80
            or any(character not in "abcdefghijklmnopqrstuvwxyz0123456789_" for character in error_code)
        ):
            raise ValueError("error_code must be lowercase letters, digits, or underscores")
        return error_code

    @staticmethod
    def _scheduled_scan_from_row(row: sqlite3.Row) -> ScheduledScanRun:
        return ScheduledScanRun(
            run_id=row["run_id"], scope=row["scope"], style=row["style"],
            trading_date=row["trading_date"], status=row["status"],
            started_at=SQLiteRepository._parse_timestamp(row["started_at"]),
            completed_at=(
                SQLiteRepository._parse_timestamp(row["completed_at"])
                if row["completed_at"] else None
            ),
            scanned_count=int(row["scanned_count"]), candidate_count=int(row["candidate_count"]),
            notification_count=int(row["notification_count"]), attempt_count=int(row["attempt_count"]),
            error_code=row["error_code"],
        )

    def claim_scheduled_scan(
        self,
        *,
        scope: str,
        style: str,
        trading_date: str,
        retry_stale_after: timedelta | None = None,
        retry_failed: bool = False,
        now: datetime | None = None,
    ) -> ScheduledScanRun | None:
        """Atomically claim one scan job, or return ``None`` when it is unavailable.

        Succeeded and skipped jobs are immutable for their identity. A failed
        job may be retried only with explicit ``retry_failed=True``. A running
        job is left alone by default; passing a positive ``retry_stale_after``
        permits an atomic takeover only after its lease is old enough. Every
        retry receives a new run ID, fencing a superseded worker from finishing
        a later claim.
        """

        scope, style, trading_date = self._scheduled_scan_key(
            scope=scope, style=style, trading_date=trading_date,
        )
        if retry_stale_after is not None and retry_stale_after <= timedelta(0):
            raise ValueError("retry_stale_after must be positive")
        started_at = now or datetime.now()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                row = connection.execute(
                    """SELECT * FROM scheduled_scan_runs
                    WHERE scope = ? AND style = ? AND trading_date = ?""",
                    (scope, style, trading_date),
                ).fetchone()
                if row is None:
                    run = ScheduledScanRun(
                        run_id=uuid.uuid4().hex, scope=scope, style=style,
                        trading_date=trading_date, status="running", started_at=started_at,
                        completed_at=None, scanned_count=0, candidate_count=0,
                        notification_count=0, attempt_count=1,
                    )
                    connection.execute(
                        """INSERT INTO scheduled_scan_runs (
                            run_id, scope, style, trading_date, status, started_at, completed_at,
                            scanned_count, candidate_count, notification_count, attempt_count, error_code
                        ) VALUES (?, ?, ?, ?, ?, ?, NULL, 0, 0, 0, 1, NULL)""",
                        (run.run_id, run.scope, run.style, run.trading_date, run.status,
                         self._timestamp(run.started_at)),
                    )
                    connection.commit()
                    return run

                current = self._scheduled_scan_from_row(row)
                should_retry_failed = current.status == "failed" and retry_failed
                should_takeover_running = current.status == "running" and retry_stale_after is not None
                if not should_retry_failed and not should_takeover_running:
                    connection.commit()
                    return None
                if should_takeover_running and started_at - current.started_at < retry_stale_after:
                    connection.commit()
                    return None

                run = ScheduledScanRun(
                    run_id=uuid.uuid4().hex, scope=scope, style=style,
                    trading_date=trading_date, status="running", started_at=started_at,
                    completed_at=None, scanned_count=0, candidate_count=0,
                    notification_count=0, attempt_count=current.attempt_count + 1,
                )
                cursor = connection.execute(
                    """UPDATE scheduled_scan_runs SET
                        run_id = ?, status = 'running', started_at = ?, completed_at = NULL,
                        scanned_count = 0, candidate_count = 0, notification_count = 0,
                        attempt_count = ?, error_code = NULL
                    WHERE scope = ? AND style = ? AND trading_date = ?
                      AND run_id = ? AND status = ?""",
                    (run.run_id, self._timestamp(run.started_at), run.attempt_count,
                     scope, style, trading_date, current.run_id, current.status),
                )
                if cursor.rowcount != 1:
                    connection.rollback()
                    return None
                connection.commit()
                return run
            except Exception:
                connection.rollback()
                raise

    def finish_scheduled_scan(
        self,
        run_id: str,
        *,
        status: Literal["succeeded", "skipped", "failed"],
        scanned_count: int = 0,
        candidate_count: int = 0,
        notification_count: int = 0,
        error_code: str | None = None,
        now: datetime | None = None,
    ) -> ScheduledScanRun:
        """Finalize an active claim with audited counts and a safe error code."""

        if status not in {"succeeded", "skipped", "failed"}:
            raise ValueError("scheduled scan status must be succeeded, skipped, or failed")
        if any(not isinstance(count, int) or isinstance(count, bool) or count < 0 for count in (
            scanned_count, candidate_count, notification_count,
        )):
            raise ValueError("scheduled scan counts must be non-negative integers")
        error_code = self._safe_error_code(error_code)
        if status == "failed" and error_code is None:
            raise ValueError("failed scheduled scans require an error_code")
        if status == "succeeded" and error_code is not None:
            raise ValueError("succeeded scheduled scans may not have an error_code")
        completed_at = now or datetime.now()
        with self._connection() as connection:
            cursor = connection.execute(
                """UPDATE scheduled_scan_runs SET
                    status = ?, completed_at = ?, scanned_count = ?, candidate_count = ?,
                    notification_count = ?, error_code = ?
                WHERE run_id = ? AND status = 'running'""",
                (status, self._timestamp(completed_at), scanned_count, candidate_count,
                 notification_count, error_code, run_id),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                raise KeyError(f"unknown or superseded scheduled scan run: {run_id}")
            row = connection.execute(
                "SELECT * FROM scheduled_scan_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            connection.commit()
        return self._scheduled_scan_from_row(row)

    def get_scheduled_scan_run(self, run_id: str) -> ScheduledScanRun:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM scheduled_scan_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown scheduled scan run: {run_id}")
        return self._scheduled_scan_from_row(row)

    def get_scheduled_scan_run_for_key(
        self, *, scope: str, style: str, trading_date: str
    ) -> ScheduledScanRun | None:
        """Return the current ledger row for one normalized scan identity."""

        scope, style, trading_date = self._scheduled_scan_key(
            scope=scope, style=style, trading_date=trading_date,
        )
        with self._connection() as connection:
            row = connection.execute(
                """SELECT * FROM scheduled_scan_runs
                WHERE scope = ? AND style = ? AND trading_date = ?""",
                (scope, style, trading_date),
            ).fetchone()
        return self._scheduled_scan_from_row(row) if row is not None else None

    def latest_scheduled_scan_run(self, *, scope: str | None = None) -> ScheduledScanRun | None:
        query = "SELECT * FROM scheduled_scan_runs"
        parameters: tuple[str, ...] = ()
        if scope is not None:
            query += " WHERE scope = ?"
            parameters = (scope,)
        query += " ORDER BY started_at DESC, run_id DESC LIMIT 1"
        with self._connection() as connection:
            row = connection.execute(query, parameters).fetchone()
        return self._scheduled_scan_from_row(row) if row is not None else None

    def list_scheduled_scan_runs(
        self, *, scope: str | None = None, limit: int = 50
    ) -> list[ScheduledScanRun]:
        if limit < 1:
            raise ValueError("limit must be positive")
        query = "SELECT * FROM scheduled_scan_runs"
        parameters: list[object] = []
        if scope is not None:
            query += " WHERE scope = ?"
            parameters.append(scope)
        query += " ORDER BY started_at DESC, run_id DESC LIMIT ?"
        parameters.append(limit)
        with self._connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [self._scheduled_scan_from_row(row) for row in rows]

    @staticmethod
    def _notification_from_row(row: Any, *, created: bool = True) -> Notification:
        keys = row.keys()
        return Notification(
            notification_id=row["notification_id"], ts_code=row["ts_code"],
            category=row["category"], title=row["title"], body=row["body"],
            created_at=SQLiteRepository._parse_timestamp(row["created_at"]),
            read_at=(
                SQLiteRepository._parse_timestamp(row["read_at"])
                if row["read_at"] else None
            ),
            dedupe_key=row["dedupe_key"], created=created,
            user_id=row["user_id"] if "user_id" in keys else DEFAULT_LOCAL_USER_ID,
        )

    def add_notification(
        self, *, ts_code: str, category: str, title: str, body: str,
        dedupe_key: str | None = None, user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> Notification:
        """Store a notification scoped to ``user_id``, idempotently when ``dedupe_key`` is set."""

        notification = Notification(
            notification_id=uuid.uuid4().hex, ts_code=ts_code, category=category,
            title=title, body=body, created_at=datetime.now(), dedupe_key=dedupe_key,
            user_id=user_id,
        )
        with self._connection() as connection:
            stored = self._insert_notification(connection, notification)
            connection.commit()
        return stored

    def list_notifications(
        self, *, unread_only: bool = False, limit: int = 50,
        user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> list[Notification]:
        if limit < 1:
            raise ValueError("limit must be positive")
        query = "SELECT * FROM notifications WHERE user_id = ?"
        params: list[object] = [user_id]
        if unread_only:
            query += " AND read_at IS NULL"
        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(limit)
        with self._connection() as connection:
            rows = connection.execute(query, params).fetchall()
        return [self._notification_from_row(row) for row in rows]

    def mark_notification_read(
        self, notification_id: str, *, user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> bool:
        """Mark one existing notification owned by ``user_id`` read."""

        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE notifications SET read_at = ? WHERE notification_id = ? AND user_id = ? AND read_at IS NULL",
                (datetime.now().isoformat(), notification_id, user_id),
            )
            if cursor.rowcount == 1:
                connection.commit()
                return True
            row = connection.execute(
                "SELECT 1 FROM notifications WHERE notification_id = ? AND user_id = ?",
                (notification_id, user_id),
            ).fetchone()
            connection.commit()
        if row is None:
            raise KeyError(f"unknown notification: {notification_id}")
        return False

    def mark_research_completion_notification_read(
        self, run_id: str, *, user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> Notification:
        """Acknowledge the durable completion notification associated with one brief."""

        dedupe_key = f"research-complete:{run_id}"
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM notifications WHERE user_id = ? AND dedupe_key = ?",
                (user_id, dedupe_key),
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown research completion notification: {run_id}")
            if row["read_at"] is None:
                connection.execute(
                    "UPDATE notifications SET read_at = ? WHERE notification_id = ? AND user_id = ?",
                    (datetime.now().isoformat(), row["notification_id"], user_id),
                )
                row = connection.execute(
                    "SELECT * FROM notifications WHERE notification_id = ? AND user_id = ?",
                    (row["notification_id"], user_id),
                ).fetchone()
            connection.commit()
        return self._notification_from_row(row)

    def mark_all_notifications_read(self, *, user_id: str = DEFAULT_LOCAL_USER_ID) -> int:
        """Mark every unread notification for ``user_id`` read and return changed count."""

        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL",
                (datetime.now().isoformat(), user_id),
            )
            connection.commit()
        return int(cursor.rowcount)

    @staticmethod
    def _signal_event_values(event: StockEvent) -> tuple[object, ...]:
        return (
            event.event_id,
            event.ts_code,
            event.name,
            event.event_type.value,
            SQLiteRepository._timestamp(event.occurred_at),
            SQLiteRepository._timestamp(event.detected_at),
            event.trigger_reason,
            event.trigger_value,
            json.dumps(event.source_ids, ensure_ascii=False),
            json.dumps(event.metadata, ensure_ascii=False, sort_keys=True),
        )

    @staticmethod
    def _stock_event_from_row(row: sqlite3.Row) -> StockEvent:
        return StockEvent(
            event_id=row["event_id"],
            ts_code=row["ts_code"],
            name=row["name"],
            event_type=row["event_type"],
            occurred_at=SQLiteRepository._parse_timestamp(row["occurred_at"]),
            detected_at=SQLiteRepository._parse_timestamp(row["detected_at"]),
            trigger_reason=row["trigger_reason"],
            trigger_value=row["trigger_value"],
            source_ids=json.loads(row["source_ids_json"]),
            metadata=json.loads(row["metadata_json"]),
        )

    def count_daily_bars(self) -> int:
        """Return the number of cached daily bars."""

        with self._connection() as connection:
            row = connection.execute("SELECT COUNT(*) AS total FROM daily_bars").fetchone()
        return int(row["total"])

    def latest_data_time(self) -> datetime | None:
        """Return the most recent cached trading timestamp, if any."""

        with self._connection() as connection:
            row = connection.execute("SELECT MAX(traded_at) AS latest FROM daily_bars").fetchone()
        return self._parse_timestamp(row["latest"]) if row and row["latest"] else None

    def get_daily_bars(
        self, ts_code: str, *, limit: int | None = None
    ) -> list[DailyBar]:
        if limit is not None and limit < 1:
            raise ValueError("limit must be a positive integer")
        with self._connection() as connection:
            known = connection.execute(
                "SELECT 1 FROM securities WHERE ts_code = ?", (ts_code,)
            ).fetchone()
            if known is None:
                raise KeyError(f"unknown security: {ts_code}")
            query = """
                SELECT ts_code, traded_at, open, high, low, close, volume, source_id
                FROM daily_bars WHERE ts_code = ? ORDER BY traded_at ASC
            """
            rows = connection.execute(query, (ts_code,)).fetchall()
        bars = [
            DailyBar(
                ts_code=row["ts_code"],
                traded_at=self._parse_timestamp(row["traded_at"]),
                open=row["open"],
                high=row["high"],
                low=row["low"],
                close=row["close"],
                volume=row["volume"],
                source_id=row["source_id"],
            )
            for row in rows
        ]
        return bars[-limit:] if limit is not None else bars

    def replace_market_rankings(
        self, items: Sequence[MarketRankingItem], *, refreshed_at: datetime, source: str = "AKShare",
    ) -> None:
        """Atomically replace all four cached rankings after a validated refresh."""

        types = ("gainers", "losers", "volume", "amount")
        keys = [(item.ranking_type, item.rank) for item in items]
        if not items or len(keys) != len(set(keys)):
            raise ValueError("market ranking cache must contain unique items")
        if any(item.ranking_type not in types or item.rank < 1 or item.rank > 10 for item in items):
            raise ValueError("invalid market ranking item")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                connection.execute("DELETE FROM market_ranking_items")
                connection.executemany(
                    """INSERT INTO market_ranking_items (
                        ranking_type, rank, ts_code, name, latest_price, change_percent,
                        volume, amount, as_of, refreshed_at, industry_name, industry_source,
                        industry_checked_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    [
                        (
                            item.ranking_type, item.rank, item.ts_code, item.name,
                            item.latest_price, item.change_percent, item.volume, item.amount,
                            self._timestamp(item.as_of), self._timestamp(refreshed_at),
                            item.industry_name, item.industry_source,
                            self._timestamp(item.industry_checked_at) if item.industry_checked_at else None,
                        )
                        for item in items
                    ],
                )
                connection.execute(
                    """INSERT INTO market_ranking_status (status_id, source, status, checked_at, error_code)
                    VALUES (1, ?, 'available', ?, NULL)
                    ON CONFLICT(status_id) DO UPDATE SET
                        source = excluded.source, status = excluded.status,
                        checked_at = excluded.checked_at, error_code = NULL""",
                    (source, self._timestamp(refreshed_at)),
                )
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def record_market_rankings_failure(
        self, *, error_code: str, checked_at: datetime, source: str = "AKShare",
    ) -> None:
        """Keep the last good cache while recording that the latest source call failed."""

        safe_error = self._safe_error_code(error_code) or "provider_request_failed"
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO market_ranking_status (status_id, source, status, checked_at, error_code)
                VALUES (1, ?, 'unavailable', ?, ?)
                ON CONFLICT(status_id) DO UPDATE SET
                    source = excluded.source, status = excluded.status,
                    checked_at = excluded.checked_at, error_code = excluded.error_code""",
                (source, self._timestamp(checked_at), safe_error),
            )
            connection.commit()

    def get_market_rankings(self) -> MarketRankingsCache:
        """Read the retained cache only; this method never contacts a provider."""

        types = ("gainers", "losers", "volume", "amount")
        with self._connection() as connection:
            status = connection.execute("SELECT * FROM market_ranking_status WHERE status_id = 1").fetchone()
            rows = connection.execute(
                """SELECT ranking_type, rank, ts_code, name, latest_price, change_percent,
                volume, amount, as_of, industry_name, industry_source, industry_checked_at
                FROM market_ranking_items
                ORDER BY ranking_type ASC, rank ASC"""
            ).fetchall()
        grouped: dict[str, list[MarketRankingItem]] = {ranking_type: [] for ranking_type in types}
        for row in rows:
            grouped[row["ranking_type"]].append(MarketRankingItem(
                ranking_type=row["ranking_type"], rank=int(row["rank"]), ts_code=row["ts_code"],
                name=row["name"], latest_price=float(row["latest_price"]),
                change_percent=float(row["change_percent"]), volume=float(row["volume"]),
                amount=float(row["amount"]), as_of=self._parse_timestamp(row["as_of"]),
                industry_name=row["industry_name"], industry_source=row["industry_source"],
                industry_checked_at=(
                    self._parse_timestamp(row["industry_checked_at"])
                    if row["industry_checked_at"] else None
                ),
            ))
        if status is None:
            return MarketRankingsCache("data_missing", "AKShare", None, None, {key: tuple(value) for key, value in grouped.items()})
        return MarketRankingsCache(
            state=status["status"], source=status["source"],
            checked_at=self._parse_timestamp(status["checked_at"]), error_code=status["error_code"],
            items={key: tuple(value) for key, value in grouped.items()},
        )

    def get_sources(
        self, source_ids: Sequence[str] | None = None
    ) -> list[SourceReference]:
        with self._connection() as connection:
            if source_ids is None:
                rows = connection.execute(
                    """SELECT source_id, source_type, title, published_at, url, excerpt
                    FROM sources ORDER BY published_at ASC, source_id ASC"""
                ).fetchall()
            else:
                ids = list(source_ids)
                if not ids:
                    return []
                placeholders = ", ".join("?" for _ in ids)
                fetched = connection.execute(
                    f"""SELECT source_id, source_type, title, published_at, url, excerpt
                    FROM sources WHERE source_id IN ({placeholders})""",
                    ids,
                ).fetchall()
                by_id = {row["source_id"]: row for row in fetched}
                missing = [source_id for source_id in ids if source_id not in by_id]
                if missing:
                    raise KeyError(f"unknown source IDs: {', '.join(missing)}")
                rows = [by_id[source_id] for source_id in ids]
        return [
            SourceReference(
                source_id=row["source_id"],
                source_type=row["source_type"],
                title=row["title"],
                published_at=self._parse_timestamp(row["published_at"]),
                url=row["url"],
                excerpt=row["excerpt"],
            )
            for row in rows
        ]

    def start_sync_run(
        self,
        *,
        symbols: Sequence[str],
        start_date: str | None,
        end_date: str | None,
        provider_name: str,
    ) -> SyncRun:
        run = SyncRun(
            run_id=uuid.uuid4().hex,
            status="running",
            started_at=datetime.now(),
            completed_at=None,
            symbols=tuple(symbols),
            start_date=start_date,
            end_date=end_date,
            provider_name=provider_name,
        )
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO sync_runs (
                    run_id, status, started_at, completed_at, symbols_json, start_date,
                    end_date, provider_name, error_code
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    run.run_id,
                    run.status,
                    self._timestamp(run.started_at),
                    None,
                    json.dumps(run.symbols),
                    run.start_date,
                    run.end_date,
                    run.provider_name,
                    None,
                ),
            )
            connection.commit()
        return run

    def finish_sync_run(self, run_id: str, *, error_code: str | None = None) -> SyncRun:
        status = "failed" if error_code else "succeeded"
        completed_at = datetime.now()
        with self._connection() as connection:
            cursor = connection.execute(
                """UPDATE sync_runs
                SET status = ?, completed_at = ?, error_code = ?
                WHERE run_id = ? AND status = 'running'""",
                (status, self._timestamp(completed_at), error_code, run_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"unknown or completed sync run: {run_id}")
            row = connection.execute(
                "SELECT * FROM sync_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
            connection.commit()
        return self._sync_run_from_row(row)

    def get_sync_run(self, run_id: str) -> SyncRun:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM sync_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        if row is None:
            raise KeyError(f"unknown sync run: {run_id}")
        return self._sync_run_from_row(row)

    def latest_sync_run(self) -> SyncRun | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM sync_runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
        return self._sync_run_from_row(row) if row is not None else None

    @classmethod
    def _sync_run_from_row(cls, row: sqlite3.Row) -> SyncRun:
        return SyncRun(
            run_id=row["run_id"],
            status=row["status"],
            started_at=cls._parse_timestamp(row["started_at"]),
            completed_at=(
                cls._parse_timestamp(row["completed_at"])
                if row["completed_at"]
                else None
            ),
            symbols=tuple(json.loads(row["symbols_json"])),
            start_date=row["start_date"],
            end_date=row["end_date"],
            provider_name=row["provider_name"],
            error_code=row["error_code"],
        )

    def get_security(self, ts_code: str) -> Security | None:
        """Look up a security in cached securities or the full directory."""

        with self._connection() as connection:
            row = connection.execute(
                "SELECT ts_code, name FROM securities WHERE ts_code = ?",
                (ts_code,),
            ).fetchone()
            if row is None:
                try:
                    row = connection.execute(
                        "SELECT ts_code, name FROM security_directory WHERE ts_code = ?",
                        (ts_code,),
                    ).fetchone()
                except sqlite3.OperationalError:
                    row = None
        if row is None:
            return None
        return Security(ts_code=row["ts_code"], name=row["name"])

    def upsert_securities_and_directory(self, securities: Sequence[Security]) -> int:
        """Batch upsert securities into both securities and security_directory."""

        records = list(securities)
        if not records:
            return 0
        now = datetime.now().isoformat()
        sec_rows = [(item.ts_code, item.name, now) for item in records]
        dir_rows = [
            (item.ts_code, item.name, item.ts_code.split(".", 1)[-1], now)
            for item in records
        ]
        with self._connection() as connection:
            connection.executemany(
                """INSERT INTO securities (ts_code, name, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET name = excluded.name, updated_at = excluded.updated_at""",
                sec_rows,
            )
            connection.executemany(
                """INSERT INTO security_directory (ts_code, name, exchange, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET name = excluded.name, exchange = excluded.exchange,
                    updated_at = excluded.updated_at""",
                dir_rows,
            )
            connection.commit()
        return len(records)

    def latest_daily_bar_dates(self) -> dict[str, datetime]:
        """Return max traded_at per security using one GROUP BY query."""

        with self._connection() as connection:
            rows = connection.execute(
                "SELECT ts_code, MAX(traded_at) AS max_traded_at FROM daily_bars GROUP BY ts_code"
            ).fetchall()
        return {
            row["ts_code"]: self._parse_timestamp(row["max_traded_at"])
            for row in rows
            if row["max_traded_at"]
        }

    def get_recent_daily_bars_bulk(self, since: datetime) -> dict[str, list[DailyBar]]:
        """Read recent daily bars for all securities in one indexed scan."""

        cutoff = self._timestamp(since)
        with self._connection() as connection:
            rows = connection.execute(
                """SELECT ts_code, traded_at, open, high, low, close, volume, source_id
                FROM daily_bars
                WHERE traded_at >= ?
                ORDER BY ts_code ASC, traded_at ASC""",
                (cutoff,),
            ).fetchall()
        grouped: dict[str, list[DailyBar]] = {}
        for row in rows:
            bar = DailyBar(
                ts_code=row["ts_code"],
                traded_at=self._parse_timestamp(row["traded_at"]),
                open=row["open"],
                high=row["high"],
                low=row["low"],
                close=row["close"],
                volume=row["volume"],
                source_id=row["source_id"],
            )
            grouped.setdefault(row["ts_code"], []).append(bar)
        return grouped

    def count_fresh_financial_snapshots(self, since: datetime) -> int:
        with self._connection() as connection:
            try:
                row = connection.execute(
                    "SELECT COUNT(*) AS count FROM financial_snapshots WHERE updated_at >= ?",
                    (since.isoformat(),),
                ).fetchone()
            except sqlite3.OperationalError:
                return 0
        return int(row["count"]) if row else 0

    def list_all_financial_snapshots(self) -> dict[str, FinancialSnapshot]:
        with self._connection() as connection:
            try:
                rows = connection.execute(
                    "SELECT ts_code, snapshot_json FROM financial_snapshots"
                ).fetchall()
            except sqlite3.OperationalError:
                return {}
        return {
            row["ts_code"]: FinancialSnapshot.model_validate_json(row["snapshot_json"])
            for row in rows
        }

    def list_all_industry_profiles(self) -> dict[str, IndustryProfile]:
        with self._connection() as connection:
            try:
                rows = connection.execute(
                    "SELECT ts_code, profile_json FROM industry_profiles"
                ).fetchall()
            except sqlite3.OperationalError:
                return {}
        return {
            row["ts_code"]: IndustryProfile.model_validate_json(row["profile_json"])
            for row in rows
        }

    def list_all_valuation_snapshots(self) -> dict[str, ValuationSnapshot]:
        with self._connection() as connection:
            try:
                rows = connection.execute(
                    "SELECT ts_code, snapshot_json FROM valuation_snapshots"
                ).fetchall()
            except sqlite3.OperationalError:
                return {}
        return {
            row["ts_code"]: ValuationSnapshot.model_validate_json(row["snapshot_json"])
            for row in rows
        }

    def list_all_risk_snapshots(self) -> dict[str, RiskSnapshot]:
        with self._connection() as connection:
            try:
                rows = connection.execute(
                    "SELECT ts_code, snapshot_json FROM risk_snapshots"
                ).fetchall()
            except sqlite3.OperationalError:
                return {}
        return {
            row["ts_code"]: RiskSnapshot.model_validate_json(row["snapshot_json"])
            for row in rows
        }

    def list_all_verified_events_recent(self, since: datetime) -> dict[str, list[VerifiedEvent]]:
        cutoff = self._timestamp(since)
        with self._connection() as connection:
            try:
                rows = connection.execute(
                    """SELECT ts_code, event_json FROM verified_events
                    WHERE occurred_at >= ?
                    ORDER BY ts_code ASC, occurred_at DESC""",
                    (cutoff,),
                ).fetchall()
            except sqlite3.OperationalError:
                return {}
        grouped: dict[str, list[VerifiedEvent]] = {}
        for row in rows:
            grouped.setdefault(row["ts_code"], []).append(
                VerifiedEvent.model_validate_json(row["event_json"])
            )
        return grouped

    def list_all_verified_risk_penalties(self) -> dict[str, list[VerifiedRiskPenalty]]:
        with self._connection() as connection:
            try:
                rows = connection.execute(
                    "SELECT ts_code, penalty_json FROM verified_risk_penalties ORDER BY ts_code, code"
                ).fetchall()
            except sqlite3.OperationalError:
                return {}
        grouped: dict[str, list[VerifiedRiskPenalty]] = {}
        for row in rows:
            grouped.setdefault(row["ts_code"], []).append(
                VerifiedRiskPenalty.model_validate_json(row["penalty_json"])
            )
        return grouped

    def _assert_sources_exist_chunked(self, source_ids: Iterable[str]) -> None:
        unique = list(dict.fromkeys(item for item in source_ids if item))
        for offset in range(0, len(unique), 500):
            self._assert_sources_exist(unique[offset:offset + 500])

    def save_financial_snapshots_batch(self, snapshots: Mapping[str, FinancialSnapshot]) -> int:
        if not snapshots:
            return 0
        self._assert_sources_exist_chunked(item.source_id for item in snapshots.values())
        now = datetime.now().isoformat()
        payload = [
            (ts_code, snapshot.model_dump_json(), now)
            for ts_code, snapshot in snapshots.items()
        ]
        with self._connection() as connection:
            connection.executemany(
                """INSERT INTO financial_snapshots (ts_code, snapshot_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET snapshot_json = excluded.snapshot_json,
                    updated_at = excluded.updated_at""",
                payload,
            )
            connection.commit()
        return len(payload)

    def save_industry_profiles_batch(self, profiles: Sequence[IndustryProfile]) -> int:
        records = list(profiles)
        if not records:
            return 0
        self._assert_sources_exist_chunked(item.source_id for item in records)
        now = datetime.now().isoformat()
        payload = [(item.ts_code, item.model_dump_json(), now) for item in records]
        with self._connection() as connection:
            connection.executemany(
                """INSERT INTO industry_profiles (ts_code, profile_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET profile_json = excluded.profile_json,
                    updated_at = excluded.updated_at""",
                payload,
            )
            connection.executemany(
                """INSERT INTO peer_industry_profiles (ts_code, profile_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET profile_json = excluded.profile_json,
                    updated_at = excluded.updated_at""",
                payload,
            )
            connection.commit()
        return len(payload)

    def save_valuation_snapshots_batch(self, snapshots: Sequence[ValuationSnapshot]) -> int:
        records = list(snapshots)
        if not records:
            return 0
        self._assert_sources_exist_chunked(
            source_id for item in records for source_id in item.source_ids
        )
        now = datetime.now().isoformat()
        payload = [(item.ts_code, item.model_dump_json(), now) for item in records]
        with self._connection() as connection:
            connection.executemany(
                """INSERT INTO valuation_snapshots (ts_code, snapshot_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET snapshot_json = excluded.snapshot_json,
                    updated_at = excluded.updated_at""",
                payload,
            )
            connection.commit()
        return len(payload)

    def save_risk_snapshots_batch(self, snapshots: Sequence[RiskSnapshot]) -> int:
        records = list(snapshots)
        if not records:
            return 0
        self._assert_sources_exist_chunked(
            source_id for item in records for source_id in item.source_ids
        )
        now = datetime.now().isoformat()
        payload = [(item.ts_code, item.model_dump_json(), now) for item in records]
        with self._connection() as connection:
            connection.executemany(
                """INSERT INTO risk_snapshots (ts_code, snapshot_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET snapshot_json = excluded.snapshot_json,
                    updated_at = excluded.updated_at""",
                payload,
            )
            connection.commit()
        return len(payload)

    def save_source_statuses_batch(self, statuses: Sequence[SourceStatus]) -> int:
        records = list(statuses)
        if not records:
            return 0
        self._assert_sources_exist_chunked(
            source_id for item in records for source_id in item.source_ids
        )
        now = datetime.now().isoformat()
        payload = [
            (
                item.ts_code, item.domain.value, item.provider, item.endpoint,
                item.model_dump_json(), now,
            )
            for item in records
        ]
        with self._connection() as connection:
            connection.executemany(
                """INSERT INTO source_statuses (
                    ts_code, domain, provider, endpoint, status_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(ts_code, domain, provider, endpoint) DO UPDATE SET
                    status_json = excluded.status_json, updated_at = excluded.updated_at""",
                payload,
            )
            connection.commit()
        return len(payload)

    @staticmethod
    def _materialize_style_caches(item: ScreenerSnapshotRow) -> ScreenerSnapshotRow:
        """Ensure all 3 server-cached v4 strategies (momentum/balanced/value) are populated."""

        has_sub = (
            item.technical_score is not None
            or item.fundamental_score is not None
            or item.valuation_score is not None
            or item.liquidity_position_score is not None
            or item.risk_lowvol_score is not None
        )
        mom_s, mom_r, mom_c = item.momentum_score, item.momentum_rating, item.momentum_coverage
        bal_s, bal_r, bal_c = item.balanced_score, item.balanced_rating, item.balanced_coverage
        val_s, val_r, val_c = item.value_score, item.value_rating, item.value_coverage
        extras = {
            "liquidity_position": item.liquidity_position_score,
            "risk_lowvol": item.risk_lowvol_score,
        }
        if has_sub:
            if mom_s is None:
                _, mom_s, mom_c, mom_enum, _ = compute_score_with_spec(
                    spec=get_builtin_strategy_for_style("momentum"),
                    technical_score=item.technical_score,
                    fundamental_score=item.fundamental_score,
                    valuation_score=item.valuation_score,
                    extra_factor_scores=extras,
                    event_delta=item.event_delta,
                    risk_penalty=item.risk_penalty,
                    hard_risk_triggered=item.hard_risk_triggered,
                )
                mom_r = RATING_LABELS[mom_enum]
            if bal_s is None:
                if item.score is not None:
                    bal_s, bal_r, bal_c = item.score, item.rating, item.coverage_rate
                else:
                    _, bal_s, bal_c, bal_enum, _ = compute_score_with_spec(
                        spec=get_builtin_strategy_for_style("balanced"),
                        technical_score=item.technical_score,
                        fundamental_score=item.fundamental_score,
                        valuation_score=item.valuation_score,
                        extra_factor_scores=extras,
                        event_delta=item.event_delta,
                        risk_penalty=item.risk_penalty,
                        hard_risk_triggered=item.hard_risk_triggered,
                    )
                    bal_r = RATING_LABELS[bal_enum]
            if val_s is None:
                _, val_s, val_c, val_enum, _ = compute_score_with_spec(
                    spec=get_builtin_strategy_for_style("value"),
                    technical_score=item.technical_score,
                    fundamental_score=item.fundamental_score,
                    valuation_score=item.valuation_score,
                    extra_factor_scores=extras,
                    event_delta=item.event_delta,
                    risk_penalty=item.risk_penalty,
                    hard_risk_triggered=item.hard_risk_triggered,
                )
                val_r = RATING_LABELS[val_enum]
        return replace(
            item,
            momentum_score=mom_s,
            momentum_rating=mom_r,
            momentum_coverage=mom_c,
            balanced_score=bal_s,
            balanced_rating=bal_r,
            balanced_coverage=bal_c,
            value_score=val_s,
            value_rating=val_r,
            value_coverage=val_c,
        )

    def bulk_upsert_screener_snapshots(self, rows: Sequence[ScreenerSnapshotRow]) -> int:
        records = [self._materialize_style_caches(item) for item in rows]
        if not records:
            return 0
        payload = [
            (
                item.ts_code,
                item.name,
                item.industry_name,
                item.latest_price,
                item.change_percent,
                item.turnover_rate,
                item.volume,
                item.amount,
                item.pe_ttm,
                item.pb,
                item.hot_rank,
                1 if item.is_csi300 else 0,
                1 if item.in_watchlist else 0,
                item.score,
                item.rating,
                item.coverage_rate,
                1 if item.hard_risk_triggered else 0,
                item.risk_penalty,
                item.risk_label,
                item.risk_tone,
                item.risk_qualified_wording,
                item.reason,
                json.dumps(list(item.data_gaps), ensure_ascii=False),
                self._timestamp(item.as_of) if item.as_of is not None else None,
                self._timestamp(item.updated_at),
                item.technical_score,
                item.fundamental_score,
                item.valuation_score,
                float(item.event_delta or 0.0),
                item.technical_rating,
                item.liquidity_position_score,
                item.risk_lowvol_score,
                item.momentum_score,
                item.momentum_rating,
                item.momentum_coverage,
                item.balanced_score,
                item.balanced_rating,
                item.balanced_coverage,
                item.value_score,
                item.value_rating,
                item.value_coverage,
            )
            for item in records
        ]
        with self._connection() as connection:
            connection.executemany(
                """INSERT INTO stock_screener_snapshot (
                    ts_code, name, industry_name, latest_price, change_percent, turnover_rate,
                    volume, amount, pe_ttm, pb, hot_rank, is_csi300, in_watchlist, score,
                    rating, coverage_rate, hard_risk_triggered, risk_penalty, risk_label,
                    risk_tone, risk_qualified_wording, reason, data_gaps_json, as_of, updated_at,
                    technical_score, fundamental_score, valuation_score, event_delta, technical_rating,
                    liquidity_position_score, risk_lowvol_score,
                    momentum_score, momentum_rating, momentum_coverage,
                    balanced_score, balanced_rating, balanced_coverage,
                    value_score, value_rating, value_coverage
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(ts_code) DO UPDATE SET
                    name = excluded.name,
                    industry_name = COALESCE(excluded.industry_name, stock_screener_snapshot.industry_name),
                    latest_price = COALESCE(excluded.latest_price, stock_screener_snapshot.latest_price),
                    change_percent = COALESCE(excluded.change_percent, stock_screener_snapshot.change_percent),
                    turnover_rate = COALESCE(excluded.turnover_rate, stock_screener_snapshot.turnover_rate),
                    volume = COALESCE(excluded.volume, stock_screener_snapshot.volume),
                    amount = COALESCE(excluded.amount, stock_screener_snapshot.amount),
                    pe_ttm = COALESCE(excluded.pe_ttm, stock_screener_snapshot.pe_ttm),
                    pb = COALESCE(excluded.pb, stock_screener_snapshot.pb),
                    hot_rank = excluded.hot_rank,
                    is_csi300 = excluded.is_csi300,
                    in_watchlist = excluded.in_watchlist,
                    score = COALESCE(excluded.score, stock_screener_snapshot.score),
                    rating = COALESCE(excluded.rating, stock_screener_snapshot.rating),
                    coverage_rate = COALESCE(excluded.coverage_rate, stock_screener_snapshot.coverage_rate),
                    hard_risk_triggered = excluded.hard_risk_triggered,
                    risk_penalty = excluded.risk_penalty,
                    risk_label = excluded.risk_label,
                    risk_tone = excluded.risk_tone,
                    risk_qualified_wording = excluded.risk_qualified_wording,
                    reason = excluded.reason,
                    data_gaps_json = excluded.data_gaps_json,
                    as_of = COALESCE(excluded.as_of, stock_screener_snapshot.as_of),
                    updated_at = excluded.updated_at,
                    technical_score = CASE WHEN excluded.score IS NOT NULL THEN excluded.technical_score ELSE stock_screener_snapshot.technical_score END,
                    fundamental_score = CASE WHEN excluded.score IS NOT NULL THEN excluded.fundamental_score ELSE stock_screener_snapshot.fundamental_score END,
                    valuation_score = CASE WHEN excluded.score IS NOT NULL THEN excluded.valuation_score ELSE stock_screener_snapshot.valuation_score END,
                    event_delta = CASE WHEN excluded.score IS NOT NULL THEN excluded.event_delta ELSE stock_screener_snapshot.event_delta END,
                    technical_rating = CASE WHEN excluded.score IS NOT NULL THEN excluded.technical_rating ELSE stock_screener_snapshot.technical_rating END,
                    liquidity_position_score = CASE WHEN excluded.score IS NOT NULL THEN COALESCE(excluded.liquidity_position_score, stock_screener_snapshot.liquidity_position_score) ELSE stock_screener_snapshot.liquidity_position_score END,
                    risk_lowvol_score = CASE WHEN excluded.score IS NOT NULL THEN COALESCE(excluded.risk_lowvol_score, stock_screener_snapshot.risk_lowvol_score) ELSE stock_screener_snapshot.risk_lowvol_score END,
                    momentum_score = CASE WHEN excluded.score IS NOT NULL THEN COALESCE(excluded.momentum_score, stock_screener_snapshot.momentum_score) ELSE stock_screener_snapshot.momentum_score END,
                    momentum_rating = CASE WHEN excluded.score IS NOT NULL THEN COALESCE(excluded.momentum_rating, stock_screener_snapshot.momentum_rating) ELSE stock_screener_snapshot.momentum_rating END,
                    momentum_coverage = CASE WHEN excluded.score IS NOT NULL THEN COALESCE(excluded.momentum_coverage, stock_screener_snapshot.momentum_coverage) ELSE stock_screener_snapshot.momentum_coverage END,
                    balanced_score = CASE WHEN excluded.score IS NOT NULL THEN COALESCE(excluded.balanced_score, stock_screener_snapshot.balanced_score) ELSE stock_screener_snapshot.balanced_score END,
                    balanced_rating = CASE WHEN excluded.score IS NOT NULL THEN COALESCE(excluded.balanced_rating, stock_screener_snapshot.balanced_rating) ELSE stock_screener_snapshot.balanced_rating END,
                    balanced_coverage = CASE WHEN excluded.score IS NOT NULL THEN COALESCE(excluded.balanced_coverage, stock_screener_snapshot.balanced_coverage) ELSE stock_screener_snapshot.balanced_coverage END,
                    value_score = CASE WHEN excluded.score IS NOT NULL THEN COALESCE(excluded.value_score, stock_screener_snapshot.value_score) ELSE stock_screener_snapshot.value_score END,
                    value_rating = CASE WHEN excluded.score IS NOT NULL THEN COALESCE(excluded.value_rating, stock_screener_snapshot.value_rating) ELSE stock_screener_snapshot.value_rating END,
                    value_coverage = CASE WHEN excluded.score IS NOT NULL THEN COALESCE(excluded.value_coverage, stock_screener_snapshot.value_coverage) ELSE stock_screener_snapshot.value_coverage END""",
                payload,
            )
            connection.commit()
        return len(payload)

    def sync_screener_watchlist_flag(self, ts_code: str, in_watchlist: bool) -> None:
        with self._connection() as connection:
            try:
                connection.execute(
                    "UPDATE stock_screener_snapshot SET in_watchlist = ? WHERE ts_code = ?",
                    (1 if in_watchlist else 0, ts_code),
                )
                connection.commit()
            except sqlite3.OperationalError:
                return

    def query_screener(
        self,
        *,
        scope: str = "all",
        query: str = "",
        industry: str | None = None,
        rating: str | None = None,
        min_score: float | None = None,
        exclude_hard_risk: bool = False,
        sort: str = "score_desc",
        style: str = "balanced",
        page: int = 1,
        page_size: int = 50,
        user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> ScreenerPage:
        safe_page = max(1, int(page))
        safe_page_size = min(200, max(1, int(page_size)))
        style_key = style if style in {"balanced", "momentum", "value"} else "balanced"
        empty_summary: dict[str, object] = {
            "total_count": 0, "scored_count": 0, "eligible_count": 0,
            "strong_count": 0, "hard_risk_count": 0, "watchlist_count": 0,
            "csi300_count": 0, "latest_as_of": None,
        }

        style_cols = {
            "momentum": (
                "COALESCE(s.momentum_score, s.score)",
                "COALESCE(s.momentum_rating, s.rating)",
                "COALESCE(s.momentum_coverage, s.coverage_rate)",
            ),
            "balanced": (
                "COALESCE(s.balanced_score, s.score)",
                "COALESCE(s.balanced_rating, s.rating)",
                "COALESCE(s.balanced_coverage, s.coverage_rate)",
            ),
            "value": (
                "COALESCE(s.value_score, s.score)",
                "COALESCE(s.value_rating, s.rating)",
                "COALESCE(s.value_coverage, s.coverage_rate)",
            ),
        }
        score_expr, rating_expr, cov_expr = style_cols[style_key]

        is_local_owner = user_id == DEFAULT_LOCAL_USER_ID
        effective_wl_expr = (
            "CASE WHEN uw.ts_code IS NOT NULL THEN uw.enabled ELSE s.in_watchlist END"
            if is_local_owner
            else "COALESCE(uw.enabled, 0)"
        )
        from_sql = (
            "FROM stock_screener_snapshot AS s "
            "LEFT JOIN user_watchlists AS uw ON uw.ts_code = s.ts_code AND uw.user_id = ?"
        )
        base_params: list[object] = [user_id]
        clauses: list[str] = []
        params: list[object] = []

        if scope == "watchlist":
            clauses.append(f"({effective_wl_expr}) = 1")
        elif scope == "csi300":
            clauses.append("s.is_csi300 = 1")
        elif scope == "high_score":
            clauses.append(
                f"s.hard_risk_triggered = 0 AND ({score_expr}) >= 55 "
                f"AND ({rating_expr}) IN ('强烈看多', '看多', '强烈关注', '适度关注')"
            )
        elif scope == "risk":
            clauses.append("s.hard_risk_triggered = 1")
        elif scope == "hot":
            clauses.append("s.hot_rank IS NOT NULL")

        needle = query.strip()
        if needle:
            like = f"%{needle.lower()}%"
            clauses.append("(LOWER(s.ts_code) LIKE ? OR LOWER(s.name) LIKE ? OR LOWER(COALESCE(s.industry_name, '')) LIKE ?)")
            params.extend((like, like, like))
        if industry:
            clauses.append("s.industry_name = ?")
            params.append(industry.strip())
        if rating:
            clauses.append(f"({rating_expr}) = ?")
            params.append(rating.strip())
        if min_score is not None:
            clauses.append(f"({score_expr}) >= ?")
            params.append(float(min_score))
        if exclude_hard_risk:
            clauses.append("s.hard_risk_triggered = 0")

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        order_map = {
            "score_desc": f"CASE WHEN ({score_expr}) IS NULL THEN 1 ELSE 0 END ASC, ({score_expr}) DESC, COALESCE(s.amount, 0) DESC, s.ts_code ASC",
            "change_desc": "CASE WHEN s.change_percent IS NULL THEN 1 ELSE 0 END ASC, s.change_percent DESC, s.ts_code ASC",
            "amount_desc": "CASE WHEN s.amount IS NULL THEN 1 ELSE 0 END ASC, s.amount DESC, s.ts_code ASC",
            "hot_asc": "CASE WHEN s.hot_rank IS NULL THEN 1 ELSE 0 END ASC, s.hot_rank ASC, COALESCE(s.amount, 0) DESC, s.ts_code ASC",
            "coverage_desc": f"CASE WHEN ({cov_expr}) IS NULL THEN 1 ELSE 0 END ASC, ({cov_expr}) DESC, COALESCE(({score_expr}), -1) DESC, s.ts_code ASC",
        }
        order_sql = order_map.get(sort, order_map["score_desc"])
        offset = (safe_page - 1) * safe_page_size

        with self._connection() as connection:
            try:
                total = int(connection.execute(
                    f"SELECT COUNT(*) AS count {from_sql} {where_sql}",
                    [*base_params, *params],
                ).fetchone()["count"])
                rows = connection.execute(
                    f"""SELECT
                        s.*,
                        ({effective_wl_expr}) AS effective_in_watchlist,
                        ({score_expr}) AS effective_score,
                        ({rating_expr}) AS effective_rating,
                        ({cov_expr}) AS effective_coverage
                    {from_sql}
                    {where_sql}
                    ORDER BY {order_sql}
                    LIMIT ? OFFSET ?""",
                    [*base_params, *params, safe_page_size, offset],
                ).fetchall()
                summary_row = connection.execute(
                    f"""SELECT
                        COUNT(*) AS total_count,
                        SUM(CASE WHEN ({score_expr}) IS NOT NULL THEN 1 ELSE 0 END) AS scored_count,
                        SUM(CASE WHEN s.hard_risk_triggered = 0 AND ({score_expr}) >= 55 AND ({rating_expr}) IN ('强烈看多', '看多', '强烈关注', '适度关注') THEN 1 ELSE 0 END) AS eligible_count,
                        SUM(CASE WHEN ({rating_expr}) IN ('强烈看多', '强烈关注') THEN 1 ELSE 0 END) AS strong_count,
                        SUM(CASE WHEN s.hard_risk_triggered = 1 THEN 1 ELSE 0 END) AS hard_risk_count,
                        SUM(CASE WHEN ({effective_wl_expr}) = 1 THEN 1 ELSE 0 END) AS watchlist_count,
                        SUM(CASE WHEN s.is_csi300 = 1 THEN 1 ELSE 0 END) AS csi300_count,
                        MAX(s.as_of) AS latest_as_of
                    {from_sql}""",
                    base_params,
                ).fetchone()
                industry_rows = connection.execute(
                    """SELECT DISTINCT industry_name FROM stock_screener_snapshot
                    WHERE industry_name IS NOT NULL AND trim(industry_name) != ''
                    ORDER BY industry_name ASC"""
                ).fetchall()
            except sqlite3.OperationalError:
                return ScreenerPage((), 0, safe_page, safe_page_size, (), empty_summary)

        summary: dict[str, object] = {
            "total_count": int(summary_row["total_count"] or 0),
            "scored_count": int(summary_row["scored_count"] or 0),
            "eligible_count": int(summary_row["eligible_count"] or 0),
            "strong_count": int(summary_row["strong_count"] or 0),
            "hard_risk_count": int(summary_row["hard_risk_count"] or 0),
            "watchlist_count": int(summary_row["watchlist_count"] or 0),
            "csi300_count": int(summary_row["csi300_count"] or 0),
            "latest_as_of": summary_row["latest_as_of"],
        }
        items = tuple(
            replace(
                self._screener_row_from_db(row),
                in_watchlist=bool(row["effective_in_watchlist"]),
                score=row["effective_score"],
                rating=row["effective_rating"],
                coverage_rate=row["effective_coverage"],
            )
            for row in rows
        )
        industries = tuple(str(row["industry_name"]) for row in industry_rows)
        return ScreenerPage(items, total, safe_page, safe_page_size, industries, summary)

    @classmethod
    def _screener_row_from_db(cls, row: sqlite3.Row) -> ScreenerSnapshotRow:
        raw_gaps = row["data_gaps_json"]
        try:
            parsed_gaps = tuple(str(item) for item in json.loads(raw_gaps)) if raw_gaps else ()
        except Exception:
            parsed_gaps = ()
        keys = set(row.keys())
        return ScreenerSnapshotRow(
            ts_code=row["ts_code"],
            name=row["name"],
            industry_name=row["industry_name"],
            latest_price=row["latest_price"],
            change_percent=row["change_percent"],
            turnover_rate=row["turnover_rate"],
            volume=row["volume"],
            amount=row["amount"],
            pe_ttm=row["pe_ttm"],
            pb=row["pb"],
            hot_rank=row["hot_rank"],
            is_csi300=bool(row["is_csi300"]),
            in_watchlist=bool(row["in_watchlist"]),
            score=row["score"],
            rating=row["rating"],
            coverage_rate=row["coverage_rate"],
            hard_risk_triggered=bool(row["hard_risk_triggered"]),
            risk_penalty=float(row["risk_penalty"] or 0.0),
            risk_label=row["risk_label"],
            risk_tone=row["risk_tone"],
            risk_qualified_wording=row["risk_qualified_wording"],
            reason=row["reason"],
            data_gaps=parsed_gaps,
            as_of=cls._parse_timestamp(row["as_of"]) if row["as_of"] else None,
            updated_at=cls._parse_timestamp(row["updated_at"]),
            technical_score=row["technical_score"] if "technical_score" in keys else None,
            fundamental_score=row["fundamental_score"] if "fundamental_score" in keys else None,
            valuation_score=row["valuation_score"] if "valuation_score" in keys else None,
            event_delta=float(row["event_delta"] or 0.0) if "event_delta" in keys else 0.0,
            technical_rating=row["technical_rating"] if "technical_rating" in keys else None,
            liquidity_position_score=row["liquidity_position_score"] if "liquidity_position_score" in keys else None,
            risk_lowvol_score=row["risk_lowvol_score"] if "risk_lowvol_score" in keys else None,
            momentum_score=row["momentum_score"] if "momentum_score" in keys else None,
            momentum_rating=row["momentum_rating"] if "momentum_rating" in keys else None,
            momentum_coverage=row["momentum_coverage"] if "momentum_coverage" in keys else None,
            balanced_score=row["balanced_score"] if "balanced_score" in keys else None,
            balanced_rating=row["balanced_rating"] if "balanced_rating" in keys else None,
            balanced_coverage=row["balanced_coverage"] if "balanced_coverage" in keys else None,
            value_score=row["value_score"] if "value_score" in keys else None,
            value_rating=row["value_rating"] if "value_rating" in keys else None,
            value_coverage=row["value_coverage"] if "value_coverage" in keys else None,
        )

    def replace_hot_stocks(self, category: str, items: Sequence[HotStockItem]) -> int:
        if category not in {"popularity", "amount", "gainers", "high_score"}:
            raise ValueError(f"unsupported hot stock category: {category}")
        records = list(items)
        payload = [
            (
                category,
                item.rank,
                item.ts_code,
                item.name,
                item.industry_name,
                item.latest_price,
                item.change_percent,
                item.amount,
                item.score,
                item.rating,
                1 if item.hard_risk_triggered else 0,
                item.risk_label,
                item.risk_tone,
                item.source_id,
                self._timestamp(item.as_of),
                self._timestamp(item.updated_at),
            )
            for item in records
        ]
        with self._connection() as connection:
            connection.execute("DELETE FROM hot_stocks WHERE category = ?", (category,))
            if payload:
                connection.executemany(
                    """INSERT INTO hot_stocks (
                        category, rank, ts_code, name, industry_name, latest_price,
                        change_percent, amount, score, rating, hard_risk_triggered,
                        risk_label, risk_tone, source_id, as_of, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    payload,
                )
            connection.commit()
        return len(payload)

    def list_hot_stocks(
        self, *, category: str | None = None, limit: int = 20,
    ) -> dict[str, list[HotStockItem]]:
        categories = (
            (category,)
            if category in {"popularity", "amount", "gainers", "high_score"}
            else ("popularity", "amount", "gainers", "high_score")
        )
        result: dict[str, list[HotStockItem]] = {cat: [] for cat in categories}
        with self._connection() as connection:
            try:
                for cat in categories:
                    rows = connection.execute(
                        "SELECT * FROM hot_stocks WHERE category = ? ORDER BY rank ASC LIMIT ?",
                        (cat, max(1, int(limit))),
                    ).fetchall()
                    result[cat] = [
                        HotStockItem(
                            category=row["category"],
                            rank=int(row["rank"]),
                            ts_code=row["ts_code"],
                            name=row["name"],
                            industry_name=row["industry_name"],
                            latest_price=row["latest_price"],
                            change_percent=row["change_percent"],
                            amount=row["amount"],
                            score=row["score"],
                            rating=row["rating"],
                            hard_risk_triggered=bool(row["hard_risk_triggered"]),
                            risk_label=row["risk_label"],
                            risk_tone=row["risk_tone"],
                            source_id=row["source_id"],
                            as_of=self._parse_timestamp(row["as_of"]),
                            updated_at=self._parse_timestamp(row["updated_at"]),
                        )
                        for row in rows
                    ]
            except sqlite3.OperationalError:
                return result
        return result

    @contextmanager
    def _quota_transaction(self):
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    def _locked_user(self, conn, user_id: str):
        # SQLite already holds the write lock. PostgreSQL serializes per account.
        lock = " FOR UPDATE" if self._dialect == "postgresql" else ""
        return conn.execute("SELECT * FROM users WHERE user_id = ?" + lock, (user_id,)).fetchone()

    def _ledger(self, conn, user_id, delta, reason, reference_id=None, note="", actor_user_id=None):
        conn.execute(
            """INSERT INTO brief_quota_ledger
               (entry_id, user_id, delta, reason, reference_id, note, actor_user_id, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (uuid.uuid4().hex, user_id, delta, reason, reference_id, note, actor_user_id,
             self._timestamp(datetime.now())),
        )

    def list_users(self, limit: int = 200) -> list[UserRecord]:
        with self._connection() as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY created_at DESC LIMIT ?", (limit,))
            return [self._user_from_row(row) for row in rows.fetchall()]

    def adjust_user_brief_quota(
        self, user_id: str, *, delta: int | None = None, set_total: int | None = None,
        actor_user_id: str, note: str = "",
    ) -> UserRecord:
        if (delta is None) == (set_total is None) or delta == 0:
            raise ValueError("invalid_quota_adjustment")
        with self._quota_transaction() as conn:
            row = self._locked_user(conn, user_id)
            if row is None:
                raise KeyError(user_id)
            old = row["brief_quota_total"]
            total = old + delta if delta is not None else set_total
            if type(total) is not int or total < row["brief_quota_used"] + row["brief_quota_reserved"]:
                raise ValueError("quota_below_consumed")
            conn.execute("UPDATE users SET brief_quota_total = ? WHERE user_id = ?", (total, user_id))
            self._ledger(conn, user_id, total - old, "admin_adjust", note=note, actor_user_id=actor_user_id)
            return self._user_from_row(self._locked_user(conn, user_id))

    @staticmethod
    def _reserve(conn, user_id: str) -> None:
        updated = conn.execute(
            """UPDATE users SET brief_quota_reserved = brief_quota_reserved + 1
               WHERE user_id = ? AND is_active = 1
               AND brief_quota_used + brief_quota_reserved < brief_quota_total""", (user_id,),
        )
        if updated.rowcount != 1:
            raise ValueError("trial_quota_exhausted")

    def create_research_job_with_quota(
        self, *, job_id: str, user_id: str, ts_code: str, name: str,
        max_active_jobs: int, created_at: datetime | None = None,
    ) -> ResearchJob:
        stamp = self._timestamp(created_at or datetime.now())
        with self._quota_transaction() as conn:
            self._locked_user(conn, user_id)
            count = conn.execute(
                """SELECT COUNT(*) AS count FROM research_jobs
                   WHERE user_id = ? AND status IN ('queued', 'running')""", (user_id,),
            ).fetchone()["count"]
            if count >= max_active_jobs:
                raise ValueError("too_many_active_jobs")
            self._reserve(conn, user_id)
            conn.execute(
                """INSERT INTO research_jobs
                   (job_id, user_id, ts_code, name, status, stage, created_at, updated_at, quota_state)
                   VALUES (?, ?, ?, ?, 'queued', 'queued', ?, ?, 'reserved')""",
                (job_id, user_id, ts_code, name, stamp, stamp),
            )
            self._ledger(conn, user_id, -1, "reserve", job_id)
            row = conn.execute("SELECT * FROM research_jobs WHERE job_id = ?", (job_id,)).fetchone()
            return self._research_job_from_row(row)

    def _release(self, conn, user_id, reference_id, consumed, note=""):
        conn.execute(
            """UPDATE users SET brief_quota_reserved = CASE WHEN brief_quota_reserved > 0
               THEN brief_quota_reserved - 1 ELSE 0 END, brief_quota_used = brief_quota_used + ?
               WHERE user_id = ?""", (int(consumed), user_id),
        )
        self._ledger(conn, user_id, 0 if consumed else 1, "consume" if consumed else "refund",
                     reference_id, note)

    def settle_research_job_quota(
        self, job_id: str, *, outcome: Literal["consumed", "refunded"], note: str = "",
    ) -> bool:
        with self._quota_transaction() as conn:
            return self._settle_job(conn, job_id, outcome, note)

    def _settle_job(self, conn, job_id, outcome, note="") -> bool:
        if outcome not in ("consumed", "refunded"):
            raise ValueError("invalid_quota_outcome")
        updated = conn.execute(
            """UPDATE research_jobs SET quota_state = ?, updated_at = ?
               WHERE job_id = ? AND quota_state = 'reserved'""",
            (outcome, self._timestamp(datetime.now()), job_id),
        )
        if updated.rowcount != 1:
            return False
        row = conn.execute("SELECT user_id FROM research_jobs WHERE job_id = ?", (job_id,)).fetchone()
        self._release(conn, row["user_id"], job_id, outcome == "consumed", note)
        return True

    def _sync_quota(self, user_id: str, reference_id: str, reason: str) -> bool:
        with self._quota_transaction() as conn:
            return self._sync_quota_in_transaction(conn, user_id, reference_id, reason)

    def _sync_quota_in_transaction(self, conn, user_id: str, reference_id: str, reason: str) -> bool:
        self._locked_user(conn, user_id)
        entries = conn.execute(
            "SELECT reason FROM brief_quota_ledger WHERE user_id = ? AND reference_id = ?",
            (user_id, reference_id),
        ).fetchall()
        if reason == "reserve":
            if entries:
                return False
            self._reserve(conn, user_id)
            self._ledger(conn, user_id, -1, reason, reference_id)
        elif len(entries) == 1 and entries[0]["reason"] == "reserve":
            self._release(conn, user_id, reference_id, reason == "consume")
        else:
            return False
        return True

    def reserve_brief_quota(self, user_id: str, reference_id: str) -> bool:
        return self._sync_quota(user_id, reference_id, "reserve")

    def consume_reserved_brief_quota(self, user_id: str, reference_id: str) -> bool:
        return self._sync_quota(user_id, reference_id, "consume")

    def refund_reserved_brief_quota(self, user_id: str, reference_id: str) -> bool:
        return self._sync_quota(user_id, reference_id, "refund")

    def create_research_job(
        self, *, job_id: str, ts_code: str, name: str,
        created_at: datetime | None = None, user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> ResearchJob:
        now = created_at or datetime.now()
        ts = self._timestamp(now)
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO research_jobs (
                    job_id, user_id, ts_code, name, status, stage, run_id, notification_id,
                    error_code, created_at, started_at, completed_at, updated_at
                ) VALUES (?, ?, ?, ?, 'queued', 'queued', NULL, NULL, NULL, ?, NULL, NULL, ?)""",
                (job_id, user_id, ts_code, name, ts, ts),
            )
            connection.commit()
        return ResearchJob(
            job_id=job_id, ts_code=ts_code, name=name, status="queued", stage="queued",
            run_id=None, notification_id=None, error_code=None,
            created_at=now, started_at=None, completed_at=None, updated_at=now,
            user_id=user_id,
        )

    def claim_research_job(self, job_id: str, *, user_id: str, ts_code: str) -> bool:
        """Only the worker that changes queued to running may call the model."""
        stamp = self._timestamp(datetime.now())
        with self._quota_transaction() as conn:
            result = conn.execute(
                """UPDATE research_jobs SET status = 'running', stage = 'enriching',
                   started_at = ?, updated_at = ?
                   WHERE job_id = ? AND status = 'queued' AND user_id = ? AND ts_code = ?
                   AND quota_state IN ('none', 'reserved')""",
                (stamp, stamp, job_id, user_id, ts_code),
            )
            return result.rowcount == 1

    def begin_research_generation(self, job_id: str, *, user_id: str) -> bool:
        with self._quota_transaction() as conn:
            result = conn.execute(
                """UPDATE research_jobs SET stage = 'generating', updated_at = ?
                   WHERE job_id = ? AND user_id = ? AND status = 'running'
                   AND stage = 'enriching' AND quota_state IN ('none', 'reserved')""",
                (self._timestamp(datetime.now()), job_id, user_id),
            )
            return result.rowcount == 1

    def update_research_job(
        self,
        job_id: str,
        *,
        status: Literal["queued", "running", "succeeded", "failed"] | None = None,
        stage: str | None = None,
        run_id: str | None = None,
        notification_id: str | None = None,
        error_code: str | None = None,
        started_at: datetime | None = None,
        completed_at: datetime | None = None,
        updated_at: datetime | None = None,
        stale_before: datetime | None = None,
    ) -> ResearchJob:
        now = updated_at or datetime.now()
        with self._quota_transaction() as connection:
            lock = " FOR UPDATE" if self._dialect == "postgresql" else ""
            row = connection.execute(
                "SELECT * FROM research_jobs WHERE job_id = ?" + lock, (job_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown research job: {job_id}")
            if stale_before is not None and (
                row["status"] not in ("queued", "running")
                or self._parse_timestamp(row["updated_at"]) >= stale_before
            ):
                return self._research_job_from_row(row)
            if row["status"] in ("succeeded", "failed") and status and status != row["status"]:
                return self._research_job_from_row(row)
            new_status = status or row["status"]
            new_stage = stage or row["stage"]
            new_run_id = run_id if run_id is not None else row["run_id"]
            new_notice = notification_id if notification_id is not None else row["notification_id"]
            new_err = error_code if error_code is not None else row["error_code"]
            new_started = self._timestamp(started_at) if started_at is not None else row["started_at"]
            new_completed = self._timestamp(completed_at) if completed_at is not None else row["completed_at"]
            connection.execute(
                """UPDATE research_jobs SET
                    status = ?, stage = ?, run_id = ?, notification_id = ?, error_code = ?,
                    started_at = ?, completed_at = ?, updated_at = ?
                WHERE job_id = ?""",
                (
                    new_status, new_stage, new_run_id, new_notice, new_err,
                    new_started, new_completed, self._timestamp(now), job_id,
                ),
            )
            # Terminal state and quota must survive crashes together.
            if status in ("succeeded", "failed") and row["quota_state"] == "reserved":
                self._settle_job(connection, job_id, "consumed" if status == "succeeded" else "refunded")
            updated = connection.execute(
                "SELECT * FROM research_jobs WHERE job_id = ?", (job_id,)
            ).fetchone()
        return self._research_job_from_row(updated)

    def get_research_job(
        self, job_id: str, *, user_id: str | None = None,
    ) -> ResearchJob | None:
        with self._connection() as connection:
            try:
                if user_id is not None:
                    row = connection.execute(
                        "SELECT * FROM research_jobs WHERE job_id = ? AND user_id = ?",
                        (job_id, user_id),
                    ).fetchone()
                else:
                    row = connection.execute(
                        "SELECT * FROM research_jobs WHERE job_id = ?", (job_id,)
                    ).fetchone()
            except sqlite3.OperationalError:
                return None
        return self._research_job_from_row(row) if row is not None else None

    def list_research_jobs(
        self, *, ts_code: str | None = None, limit: int = 20,
        user_id: str = DEFAULT_LOCAL_USER_ID,
    ) -> list[ResearchJob]:
        with self._connection() as connection:
            try:
                if ts_code:
                    rows = connection.execute(
                        "SELECT * FROM research_jobs WHERE user_id = ? AND ts_code = ? ORDER BY created_at DESC LIMIT ?",
                        (user_id, ts_code, max(1, int(limit))),
                    ).fetchall()
                else:
                    rows = connection.execute(
                        "SELECT * FROM research_jobs WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                        (user_id, max(1, int(limit))),
                    ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [self._research_job_from_row(row) for row in rows]

    def count_active_research_jobs(self, *, user_id: str = DEFAULT_LOCAL_USER_ID) -> int:
        with self._connection() as connection:
            try:
                row = connection.execute(
                    "SELECT COUNT(*) AS count FROM research_jobs WHERE user_id = ? AND status IN ('queued', 'running')",
                    (user_id,),
                ).fetchone()
                return int(row["count"] or 0) if row is not None else 0
            except sqlite3.OperationalError:
                return 0

    def list_stale_active_research_jobs(self, *, older_than: datetime) -> list[ResearchJob]:
        cutoff = self._timestamp(older_than)
        with self._connection() as connection:
            try:
                rows = connection.execute(
                    """SELECT * FROM research_jobs
                    WHERE status IN ('queued', 'running') AND updated_at < ?
                    ORDER BY updated_at ASC""",
                    (cutoff,),
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [self._research_job_from_row(row) for row in rows]

    @classmethod
    def _research_job_from_row(cls, row: Any) -> ResearchJob:
        keys = row.keys()
        return ResearchJob(
            quota_state=row["quota_state"] if "quota_state" in keys else "none",
            job_id=row["job_id"],
            ts_code=row["ts_code"],
            name=row["name"],
            status=row["status"],
            stage=row["stage"],
            run_id=row["run_id"],
            notification_id=row["notification_id"],
            error_code=row["error_code"],
            created_at=cls._parse_timestamp(row["created_at"]),
            started_at=cls._parse_timestamp(row["started_at"]) if row["started_at"] else None,
            completed_at=cls._parse_timestamp(row["completed_at"]) if row["completed_at"] else None,
            updated_at=cls._parse_timestamp(row["updated_at"]),
            user_id=row["user_id"] if "user_id" in keys else DEFAULT_LOCAL_USER_ID,
        )

    def list_all_screener_snapshots(self) -> list[ScreenerSnapshotRow]:
        """Return all persisted screener snapshot rows strictly read-only."""

        with self._connection() as connection:
            try:
                rows = connection.execute(
                    "SELECT * FROM stock_screener_snapshot ORDER BY ts_code ASC"
                ).fetchall()
            except sqlite3.OperationalError:
                return []
        return [self._screener_row_from_db(row) for row in rows]

    def get_runtime_settings(self) -> tuple[dict[str, str], datetime | None]:
        """Read persisted runtime setting overrides without mutating schema."""

        with self._connection() as connection:
            try:
                rows = connection.execute(
                    "SELECT setting_key, setting_value, updated_at FROM runtime_settings"
                ).fetchall()
            except sqlite3.OperationalError:
                return {}, None
        overrides: dict[str, str] = {}
        latest_updated: datetime | None = None
        for row in rows:
            overrides[str(row["setting_key"])] = str(row["setting_value"])
            ts = self._parse_timestamp(row["updated_at"])
            if latest_updated is None or ts > latest_updated:
                latest_updated = ts
        return overrides, latest_updated

    def set_runtime_settings(
        self,
        updates: dict[str, str | None],
        *,
        updated_at: datetime | None = None,
    ) -> tuple[dict[str, str], datetime | None]:
        """Persist runtime setting overrides; None deletes the key override."""

        now = updated_at or datetime.now()
        stamp = self._timestamp(now)
        with self._connection() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS runtime_settings (
                    setting_key TEXT PRIMARY KEY,
                    setting_value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            for key, value in updates.items():
                if value is None:
                    connection.execute(
                        "DELETE FROM runtime_settings WHERE setting_key = ?",
                        (key,),
                    )
                else:
                    connection.execute(
                        """
                        INSERT INTO runtime_settings(setting_key, setting_value, updated_at)
                        VALUES (?, ?, ?)
                        ON CONFLICT(setting_key) DO UPDATE SET
                            setting_value = excluded.setting_value,
                            updated_at = excluded.updated_at
                        """,
                        (key, str(value), stamp),
                    )
            connection.commit()
        return self.get_runtime_settings()

    # --- Per-user settings (BYOK & model/agent preferences) -------------
    def get_user_settings(self, user_id: str) -> tuple[dict[str, str], datetime | None]:
        """Read persisted per-user setting overrides strictly scoped to ``user_id``."""

        with self._connection() as connection:
            try:
                rows = connection.execute(
                    "SELECT setting_key, setting_value, updated_at FROM user_settings WHERE user_id = ?",
                    (user_id,),
                ).fetchall()
            except sqlite3.OperationalError:
                return {}, None
        overrides: dict[str, str] = {}
        latest_updated: datetime | None = None
        for row in rows:
            overrides[str(row["setting_key"])] = str(row["setting_value"])
            ts = self._parse_timestamp(row["updated_at"])
            if latest_updated is None or ts > latest_updated:
                latest_updated = ts
        return overrides, latest_updated

    def set_user_settings(
        self,
        user_id: str,
        updates: dict[str, str | None],
        *,
        updated_at: datetime | None = None,
    ) -> tuple[dict[str, str], datetime | None]:
        """Persist per-user setting overrides; None deletes the key override."""

        now = updated_at or datetime.now()
        stamp = self._timestamp(now)
        with self._connection() as connection:
            for key, value in updates.items():
                if value is None:
                    connection.execute(
                        "DELETE FROM user_settings WHERE user_id = ? AND setting_key = ?",
                        (user_id, key),
                    )
                else:
                    connection.execute(
                        """
                        INSERT INTO user_settings(user_id, setting_key, setting_value, updated_at)
                        VALUES (?, ?, ?, ?)
                        ON CONFLICT(user_id, setting_key) DO UPDATE SET
                            setting_value = excluded.setting_value,
                            updated_at = excluded.updated_at
                        """,
                        (user_id, key, str(value), stamp),
                    )
            connection.commit()
        return self.get_user_settings(user_id)

    # --- Users, invite codes, and refresh-token sessions ----------------
    @classmethod
    def _user_from_row(cls, row: Any) -> UserRecord:
        return UserRecord(
            brief_quota_total=row["brief_quota_total"],
            brief_quota_used=row["brief_quota_used"],
            brief_quota_reserved=row["brief_quota_reserved"],
            user_id=str(row["user_id"]),
            email=str(row["email"]),
            display_name=str(row["display_name"]),
            password_hash=str(row["password_hash"]),
            role="admin" if str(row["role"]) == "admin" else "user",
            is_active=bool(row["is_active"]),
            invited_by_code=str(row["invited_by_code"]) if row["invited_by_code"] else None,
            created_at=cls._parse_timestamp(row["created_at"]),
            last_login_at=cls._parse_timestamp(row["last_login_at"]) if row["last_login_at"] else None,
        )

    @classmethod
    def _invite_from_row(cls, row: Any) -> InviteCodeRecord:
        return InviteCodeRecord(
            initial_brief_quota=row["initial_brief_quota"],
            code=str(row["code"]),
            created_by_user_id=str(row["created_by_user_id"]),
            max_uses=int(row["max_uses"]),
            used_count=int(row["used_count"]),
            note=str(row["note"] or ""),
            expires_at=cls._parse_timestamp(row["expires_at"]) if row["expires_at"] else None,
            revoked_at=cls._parse_timestamp(row["revoked_at"]) if row["revoked_at"] else None,
            created_at=cls._parse_timestamp(row["created_at"]),
        )

    @classmethod
    def _session_from_row(cls, row: Any) -> UserSessionRecord:
        return UserSessionRecord(
            session_id=str(row["session_id"]),
            user_id=str(row["user_id"]),
            refresh_token_hash=str(row["refresh_token_hash"]),
            user_agent=str(row["user_agent"] or ""),
            ip_address=str(row["ip_address"] or ""),
            expires_at=cls._parse_timestamp(row["expires_at"]),
            revoked_at=cls._parse_timestamp(row["revoked_at"]) if row["revoked_at"] else None,
            created_at=cls._parse_timestamp(row["created_at"]),
        )

    def create_user(
        self,
        *,
        email: str,
        display_name: str,
        password_hash: str,
        role: Literal["user", "admin"] = "user",
        invited_by_code: str | None = None,
        user_id: str | None = None,
        now: datetime | None = None,
    ) -> UserRecord:
        uid = user_id or f"usr_{uuid.uuid4().hex[:16]}"
        normalized_email = email.strip().lower()
        stamp = self._timestamp(now or datetime.now())
        with self._connection() as connection:
            existing = connection.execute(
                "SELECT 1 FROM users WHERE email = ?", (normalized_email,)
            ).fetchone()
            if existing is not None:
                raise ValueError("email_already_registered")
            connection.execute(
                """INSERT INTO users (
                    user_id, email, display_name, password_hash, role, is_active,
                    invited_by_code, created_at, last_login_at
                ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, NULL)""",
                (uid, normalized_email, display_name.strip(), password_hash, role, invited_by_code, stamp),
            )
            row = connection.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
            connection.commit()
        return self._user_from_row(row)

    def get_user_by_id(self, user_id: str) -> UserRecord | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE user_id = ?", (user_id,)
            ).fetchone()
        return self._user_from_row(row) if row is not None else None

    def get_user_by_email(self, email: str) -> UserRecord | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM users WHERE email = ?", (email.strip().lower(),)
            ).fetchone()
        return self._user_from_row(row) if row is not None else None

    def update_user_last_login(self, user_id: str, *, now: datetime | None = None) -> None:
        stamp = self._timestamp(now or datetime.now())
        with self._connection() as connection:
            connection.execute(
                "UPDATE users SET last_login_at = ? WHERE user_id = ?",
                (stamp, user_id),
            )
            connection.commit()

    def create_invite_code(
        self,
        *,
        code: str,
        created_by_user_id: str,
        max_uses: int = 1,
        note: str = "",
        expires_at: datetime | None = None,
        now: datetime | None = None,
        initial_brief_quota: int | None = None,
    ) -> InviteCodeRecord:
        normalized_code = code.strip().upper()
        stamp = self._timestamp(now or datetime.now())
        exp = self._timestamp(expires_at) if expires_at is not None else None
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO invite_codes (
                    code, created_by_user_id, max_uses, used_count, note, expires_at, revoked_at, created_at, initial_brief_quota
                ) VALUES (?, ?, ?, 0, ?, ?, NULL, ?, ?)""",
                (normalized_code, created_by_user_id, max(1, int(max_uses)), note.strip(), exp, stamp, initial_brief_quota),
            )
            row = connection.execute(
                "SELECT * FROM invite_codes WHERE code = ?", (normalized_code,)
            ).fetchone()
            connection.commit()
        return self._invite_from_row(row)

    def list_invite_codes(self, *, limit: int = 100) -> list[InviteCodeRecord]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM invite_codes ORDER BY created_at DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [self._invite_from_row(row) for row in rows]

    def revoke_invite_code(self, code: str, *, now: datetime | None = None) -> bool:
        normalized_code = code.strip().upper()
        stamp = self._timestamp(now or datetime.now())
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE invite_codes SET revoked_at = ? WHERE code = ? AND revoked_at IS NULL",
                (stamp, normalized_code),
            )
            connection.commit()
        return int(cursor.rowcount) == 1

    def redeem_invite_and_create_user(
        self,
        *,
        invite_code: str,
        default_trial_brief_quota: int = 5,
        email: str,
        display_name: str,
        password_hash: str,
        now: datetime | None = None,
    ) -> UserRecord:
        """Atomically verify & consume one invite code slot and create the user account."""

        current = now or datetime.now()
        stamp = self._timestamp(current)
        normalized_code = invite_code.strip().upper()
        normalized_email = email.strip().lower()
        uid = f"usr_{uuid.uuid4().hex[:16]}"
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                if connection.execute(
                    "SELECT 1 FROM users WHERE email = ?", (normalized_email,)
                ).fetchone() is not None:
                    raise ValueError("email_already_registered")

                inv = connection.execute(
                    "SELECT * FROM invite_codes WHERE code = ?", (normalized_code,)
                ).fetchone()
                if inv is None or inv["revoked_at"] is not None:
                    raise ValueError("invite_code_invalid")
                if inv["expires_at"] and self._parse_timestamp(inv["expires_at"]) < current:
                    raise ValueError("invite_code_expired")
                if int(inv["used_count"]) >= int(inv["max_uses"]):
                    raise ValueError("invite_code_exhausted")

                updated = connection.execute(
                    """UPDATE invite_codes
                    SET used_count = used_count + 1
                    WHERE code = ? AND revoked_at IS NULL AND used_count < max_uses""",
                    (normalized_code,),
                )
                if int(updated.rowcount) != 1:
                    raise ValueError("invite_code_exhausted")

                granted = inv["initial_brief_quota"]
                if granted is None:
                    granted = default_trial_brief_quota
                connection.execute(
                    """INSERT INTO users (
                        user_id, email, display_name, password_hash, role, is_active,
                        invited_by_code, created_at, last_login_at, brief_quota_total
                    ) VALUES (?, ?, ?, ?, 'user', 1, ?, ?, NULL, ?)""",
                    (uid, normalized_email, display_name.strip(), password_hash, normalized_code, stamp, granted),
                )
                self._ledger(connection, uid, granted, "initial_trial", normalized_code)
                row = connection.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        return self._user_from_row(row)

    def create_user_session(
        self,
        *,
        user_id: str,
        refresh_token_hash: str,
        expires_at: datetime,
        user_agent: str = "",
        ip_address: str = "",
        now: datetime | None = None,
    ) -> UserSessionRecord:
        sid = f"ses_{uuid.uuid4().hex[:20]}"
        stamp = self._timestamp(now or datetime.now())
        exp = self._timestamp(expires_at)
        with self._connection() as connection:
            connection.execute(
                """INSERT INTO user_sessions (
                    session_id, user_id, refresh_token_hash, user_agent, ip_address,
                    expires_at, revoked_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?)""",
                (sid, user_id, refresh_token_hash, user_agent[:240], ip_address[:80], exp, stamp),
            )
            row = connection.execute(
                "SELECT * FROM user_sessions WHERE session_id = ?", (sid,)
            ).fetchone()
            connection.commit()
        return self._session_from_row(row)

    def get_user_session_by_token_hash(self, refresh_token_hash: str) -> UserSessionRecord | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM user_sessions WHERE refresh_token_hash = ?",
                (refresh_token_hash,),
            ).fetchone()
        return self._session_from_row(row) if row is not None else None

    def revoke_user_session(self, session_id: str, *, now: datetime | None = None) -> bool:
        stamp = self._timestamp(now or datetime.now())
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE user_sessions SET revoked_at = ? WHERE session_id = ? AND revoked_at IS NULL",
                (stamp, session_id),
            )
            connection.commit()
        return bool(cursor.rowcount > 0)

    def revoke_all_user_sessions(self, user_id: str, *, now: datetime | None = None) -> int:
        stamp = self._timestamp(now or datetime.now())
        with self._connection() as connection:
            cursor = connection.execute(
                "UPDATE user_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                (stamp, user_id),
            )
            connection.commit()
        return int(cursor.rowcount)
