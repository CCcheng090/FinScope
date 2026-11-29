"""Public DTOs for the cache-only research overview."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class CandidateRiskTone(StrEnum):
    POSITIVE = "positive"
    WATCH = "watch"
    RISK = "risk"
    INFO = "info"
    UNCOVERED = "uncovered"
    NEUTRAL = "neutral"


class CandidateDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    ts_code: str
    name: str
    rating: str
    score: float
    coverage_rate: float
    hard_risk_triggered: bool
    risk_penalty: float
    risk_status: "CandidateRiskStatusDTO"
    reason: str
    as_of: datetime
    data_gaps: list[str]


class CandidateRiskStatusDTO(BaseModel):
    """Backend-owned, qualified presentation of persisted risk facts."""

    model_config = ConfigDict(frozen=True)

    label: str
    tone: CandidateRiskTone
    qualified_wording: str


class OverviewDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    scan_scope: str
    csi300_scan: dict[str, object]
    latest_scheduled_scan: dict[str, object] | None
    candidates: list[CandidateDTO]
    csi300_candidates: list[CandidateDTO]
    unread_notifications: dict[str, int]


class StockListDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list["StockSearchItemDTO"]


from .stocks import StockSearchItemDTO  # noqa: E402  # resolved after local DTO declarations
