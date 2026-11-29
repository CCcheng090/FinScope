"""Validated configuration for deterministic event detectors."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class SignalRuleConfig(BaseModel):
    volume_enabled: bool = True
    volume_lookback: int = Field(default=5, ge=2, le=60)
    volume_threshold: float = Field(default=2.0, gt=1, le=20)
    price_enabled: bool = True
    price_change_threshold: float = Field(default=0.05, gt=0, le=1)
    trend_enabled: bool = True
    short_window: int = Field(default=5, ge=2, le=60)
    long_window: int = Field(default=20, ge=3, le=250)

    @model_validator(mode="after")
    def short_window_precedes_long_window(self) -> "SignalRuleConfig":
        if self.short_window >= self.long_window:
            raise ValueError("short_window must be smaller than long_window")
        return self

