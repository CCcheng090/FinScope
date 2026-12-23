"""Public DTOs for security lookup and the single-stock workbench."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StockSearchItemDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    ts_code: str
    name: str
    enabled: bool


class DailyBarDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    traded_at: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    ma5: float | None
    ma20: float | None
    ma60: float | None
    source_id: str


class DailyBarSeriesDTO(BaseModel):
    """Read-only, range-filtered daily bars from the local SQLite cache."""

    model_config = ConfigDict(frozen=True)

    ts_code: str
    requested_range: Literal["1m", "3m", "6m", "1y", "all"]
    state: str
    available_from: datetime | None
    available_to: datetime | None
    total_count: int
    bars: list[DailyBarDTO]


class IntradayBarDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    traded_at: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    source_id: str


class IntradayBarSeriesDTO(BaseModel):
    """Read-only intraday bars from the local SQLite cache."""

    model_config = ConfigDict(frozen=True)

    ts_code: str
    period: Literal["1", "5", "15", "30", "60"]
    session_date: str
    state: str
    checked_at: datetime | None
    as_of: datetime | None
    error_code: str | None
    bars: list[IntradayBarDTO]


class AvailabilityDTO(BaseModel):
    """Explicit local-cache availability; empty values are never negative facts."""

    model_config = ConfigDict(frozen=True)

    state: str
    data: dict[str, object] | None = None


class ScorecardAvailabilityDTO(AvailabilityDTO):
    model_config = ConfigDict(frozen=True)

    gaps: list[str] = Field(default_factory=list)


class SourceDTO(BaseModel):
    """Auditable source identity with an optional sanitized public URL."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: str
    source_type: str
    title: str
    published_at: datetime
    excerpt: str
    url: str | None = None


class SourceCollectionDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: str
    items: list[SourceDTO]


class SourceStatusDTO(BaseModel):
    """Safe source availability only; provider internals never leave SQLite."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ts_code: str
    domain: str
    availability: str
    checked_at: datetime
    as_of: datetime | None
    source_ids: list[str]
    error_code: str | None


class SourceStatusCollectionDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: str
    items: list[SourceStatusDTO]


class StockListDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[StockSearchItemDTO]


class WatchlistCreateDTO(BaseModel):
    """Explicit user request to add one locally known security to the watchlist."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    ts_code: str
    name: str = Field(min_length=1, max_length=80)


class WorkbenchTradingProfileDTO(BaseModel):
    """Deterministic A-share position, liquidity, drawdown, and limit-price facts."""

    model_config = ConfigDict(frozen=True)

    bar_count: int = 0
    latest_close: float | None = None
    avg_amount_20d_yuan: float | None = None
    low_liquidity_2e: bool | None = None
    chg_5d_pct: float | None = None
    zone_window_bars: int = 0
    zone_120d: float | None = None
    chase_high_warning: bool | None = None
    risk_window_bars: int = 0
    ann_vol_pct: float | None = None
    max_drawdown_pct: float | None = None
    worst_5d_pct: float | None = None
    worst_20d_pct: float | None = None
    next_limit_up: float | None = None
    next_limit_down: float | None = None
    limit_ratio: float | None = None


class WorkbenchRecentBriefDTO(BaseModel):
    """Compact summary of an archived AI brief for the current stock."""

    model_config = ConfigDict(frozen=True)

    run_id: str
    model_name: str
    prompt_version: str
    created_at: str
    snapshot_state: str
    risk_level: str | None = None
    final_summary: str
    verdict_winner: str | None = None
    verdict_conviction: str | None = None
    debate_rounds_completed: int | None = None
    debate_complete: bool | None = None
    debate_integrity_note: str | None = None


class WorkbenchDTO(BaseModel):
    """Typed browser contract for one cached research workbench."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    identity: dict[str, object]
    market: dict[str, object]
    scorecard: ScorecardAvailabilityDTO
    risk: dict[str, object]
    financial: AvailabilityDTO
    industry: AvailabilityDTO
    valuation: AvailabilityDTO
    verified_events: dict[str, object]
    source_statuses: SourceStatusCollectionDTO
    sources: SourceCollectionDTO
    provenance: dict[str, object]
    trading_profile: WorkbenchTradingProfileDTO | None = None
    recent_briefs: list[WorkbenchRecentBriefDTO] = Field(default_factory=list)


class ScreenerRiskStatusDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str
    tone: str
    qualified_wording: str


class ScreenerItemDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    ts_code: str
    name: str
    industry_name: str | None = None
    latest_price: float | None = None
    change_percent: float | None = None
    turnover_rate: float | None = None
    volume: float | None = None
    amount: float | None = None
    pe_ttm: float | None = None
    pb: float | None = None
    hot_rank: int | None = None
    is_csi300: bool
    in_watchlist: bool
    score: float | None = None
    rating: str | None = None
    coverage_rate: float | None = None
    hard_risk_triggered: bool
    risk_penalty: float = 0.0
    risk_status: ScreenerRiskStatusDTO
    reason: str
    data_gaps: list[str]
    as_of: datetime | None = None
    technical_score: float | None = None
    fundamental_score: float | None = None
    valuation_score: float | None = None
    technical_rating: str | None = None


class ScreenerSummaryDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    total_count: int
    scored_count: int
    eligible_count: int
    strong_count: int
    hard_risk_count: int
    watchlist_count: int
    csi300_count: int
    latest_as_of: str | None = None


class ScreenerPageDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[ScreenerItemDTO]
    total: int
    page: int
    page_size: int
    style: Literal["balanced", "momentum", "value"] = "balanced"
    industries: list[str]
    summary: ScreenerSummaryDTO


class HotStockDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    category: Literal["popularity", "amount", "gainers", "high_score"]
    rank: int
    ts_code: str
    name: str
    industry_name: str | None = None
    latest_price: float | None = None
    change_percent: float | None = None
    amount: float | None = None
    score: float | None = None
    rating: str | None = None
    hard_risk_triggered: bool = False
    risk_label: str | None = None
    risk_tone: str | None = None
    as_of: datetime


class HotStocksDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: dict[str, list[HotStockDTO]]
