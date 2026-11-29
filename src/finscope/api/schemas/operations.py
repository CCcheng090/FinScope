"""Typed operational read models."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class LatestScanDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    latest_scheduled_scan: dict[str, object] | None


class LatestCsi300RefreshDTO(BaseModel):
    """Persisted CSI 300 refresh status; reading it never starts work."""

    model_config = ConfigDict(frozen=True)

    latest_csi300_refresh: dict[str, object] | None


class HealthDTO(BaseModel):
    """Typed, local-only health projection for the browser API."""

    model_config = ConfigDict(frozen=True)

    schema_ready: bool
    daily_bar_count: int
    latest_cache_at: datetime | None
    latest_scheduled_scan: dict[str, object] | None
    state: str
    app_version: str
