"""Typed operational read models."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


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


class WarmupStatusDTO(BaseModel):
    """Read-only status of the startup/background full-market warmup."""

    model_config = ConfigDict(frozen=True)

    state: str
    stage: str
    stage_label: str
    progress_percent: int
    data_as_of: str | None = None
    covered_count: int = 0
    total_count: int = 0
    scored_count: int = 0
    started_at: str | None = None
    completed_at: str | None = None
    updated_at: str | None = None
    error_code: str | None = None


class LLMProviderPresetDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    label: str
    base_url: str
    default_model: str
    models: list[str] = Field(default_factory=list)


class RuntimeConfigDTO(BaseModel):
    """Masked runtime LLM and data-provider settings; never carries plaintext secrets."""

    model_config = ConfigDict(frozen=True)

    llm_enabled: bool
    llm_base_url: str
    llm_model: str
    has_llm_api_key: bool
    llm_api_key_masked: str | None = None
    llm_api_key_source: Literal["saved", "env", "unset"]
    llm_timeout_seconds: float
    llm_max_tokens: int
    has_tushare_token: bool
    tushare_token_masked: str | None = None
    tushare_token_source: Literal["saved", "env", "unset"]
    updated_at: str | None = None
    presets: list[LLMProviderPresetDTO] = Field(default_factory=list)


class RuntimeConfigUpdateRequest(BaseModel):
    """Explicit POST payload for persisting and hot-reloading runtime settings."""

    model_config = ConfigDict(extra="forbid")

    llm_enabled: bool | None = None
    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    clear_llm_api_key: bool = False
    llm_timeout_seconds: float | None = Field(default=None, ge=5.0, le=300.0)
    llm_max_tokens: int | None = Field(default=None, ge=256, le=32768)
    tushare_token: str | None = None
    clear_tushare_token: bool = False

    @field_validator("llm_base_url")
    @classmethod
    def _validate_base_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned or not cleaned.startswith(("http://", "https://")):
            raise ValueError("llm_base_url must start with http:// or https://")
        return cleaned

    @field_validator("llm_model")
    @classmethod
    def _validate_model(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("llm_model must not be blank")
        return cleaned


class LLMConnectionTestRequest(BaseModel):
    """Optional draft parameters for explicit LLM connection testing."""

    model_config = ConfigDict(extra="forbid")

    llm_base_url: str | None = None
    llm_model: str | None = None
    llm_api_key: str | None = None
    llm_timeout_seconds: float | None = Field(default=None, ge=5.0, le=300.0)

    @field_validator("llm_base_url")
    @classmethod
    def _validate_base_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned or not cleaned.startswith(("http://", "https://")):
            raise ValueError("llm_base_url must start with http:// or https://")
        return cleaned

    @field_validator("llm_model")
    @classmethod
    def _validate_model(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("llm_model must not be blank")
        return cleaned


class TushareConnectionTestRequest(BaseModel):
    """Optional draft token for explicit Tushare connection testing."""

    model_config = ConfigDict(extra="forbid")

    tushare_token: str | None = None


class ConnectionTestResultDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    ok: bool
    target: Literal["llm", "tushare"]
    provider_url: str
    model: str | None = None
    latency_ms: int
    message: str
    error_code: str | None = None
