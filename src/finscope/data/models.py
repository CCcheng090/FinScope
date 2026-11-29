"""Validated records exposed by FinScope data providers."""

from __future__ import annotations

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, model_validator

from finscope.models import SourceReference


class Security(BaseModel):
    """A security available in the provider's watchlist."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH|BJ)$")
    name: str = Field(min_length=1)


class Csi300Constituent(BaseModel):
    """One source-backed member of a verified CSI 300 directory snapshot."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH)$")
    name: str = Field(min_length=1)
    as_of: datetime
    source_id: str = Field(min_length=1)


class DailyBar(BaseModel):
    """One daily market bar; Tushare-backed volume uses lots (手)."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH|BJ)$")
    traded_at: datetime
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(ge=0)
    source_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def prices_form_a_valid_range(self) -> "DailyBar":
        if self.low > self.high:
            raise ValueError("low cannot exceed high")
        if not self.low <= self.open <= self.high:
            raise ValueError("open must be between low and high")
        if not self.low <= self.close <= self.high:
            raise ValueError("close must be between low and high")
        return self


class IntradayBar(BaseModel):
    """One source-backed A-share intraday OHLCV bar."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH|BJ)$")
    period: str = Field(pattern=r"^(1|5|15|30|60)$")
    traded_at: datetime
    open: float = Field(gt=0)
    high: float = Field(gt=0)
    low: float = Field(gt=0)
    close: float = Field(gt=0)
    volume: float = Field(ge=0)
    source_id: str = Field(min_length=1)

    @model_validator(mode="after")
    def prices_form_a_valid_range(self) -> "IntradayBar":
        if self.low > self.high:
            raise ValueError("low cannot exceed high")
        if not self.low <= self.open <= self.high:
            raise ValueError("open must be between low and high")
        if not self.low <= self.close <= self.high:
            raise ValueError("close must be between low and high")
        return self


class DataSnapshot(BaseModel):
    """A self-contained, validated offline dataset."""

    model_config = ConfigDict(frozen=True)

    securities: list[Security] = Field(min_length=1)
    daily_bars: list[DailyBar] = Field(min_length=1)
    sources: list[SourceReference] = Field(min_length=1)

    @model_validator(mode="after")
    def references_are_consistent(self) -> "DataSnapshot":
        security_codes = [security.ts_code for security in self.securities]
        if len(security_codes) != len(set(security_codes)):
            raise ValueError("security ts_code values must be unique")

        source_ids = [source.source_id for source in self.sources]
        if len(source_ids) != len(set(source_ids)):
            raise ValueError("source_id values must be unique")

        known_codes = set(security_codes)
        known_sources = set(source_ids)
        for bar in self.daily_bars:
            if bar.ts_code not in known_codes:
                raise ValueError(f"unknown security in daily bar: {bar.ts_code}")
            if bar.source_id not in known_sources:
                raise ValueError(f"unknown source in daily bar: {bar.source_id}")
        return self
