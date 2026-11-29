"""User-managed watchlist contracts shared by storage and UI."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class WatchlistEntry(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH|BJ)$")
    name: str = Field(min_length=1, max_length=80)
    enabled: bool = True
    added_at: datetime = Field(default_factory=datetime.now)
    notes: str = Field(default="", max_length=500)

