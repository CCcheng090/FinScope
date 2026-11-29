"""Read-only DTOs for a manually refreshed market-ranking cache."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class MarketRankingItemDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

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


class MarketRankingsDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: str
    source: str
    checked_at: datetime | None
    error_code: str | None
    items: dict[str, list[MarketRankingItemDTO]] = Field(default_factory=dict)
