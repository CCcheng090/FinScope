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
