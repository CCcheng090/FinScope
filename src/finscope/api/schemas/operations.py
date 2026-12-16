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
    reasoning_models: list[str] = Field(default_factory=list)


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
    llm_thinking_mode: Literal["auto", "enabled", "disabled"] = "auto"
    llm_debate_rounds: int = 2
    agent_strategy_pack_id: str = "institutional_balanced"
    scoring_strategy_id: str = "attention_v3_tv_balanced"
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
    llm_timeout_seconds: float | None = Field(default=None, ge=5.0, le=600.0)
    llm_max_tokens: int | None = Field(default=None, ge=512, le=65536)
    llm_thinking_mode: Literal["auto", "enabled", "disabled"] | None = None
    llm_debate_rounds: int | None = Field(default=None, ge=1, le=3)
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
    llm_timeout_seconds: float | None = Field(default=None, ge=5.0, le=600.0)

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


class AgentRoleStrategyDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    role_name: str
    persona_title: str
    methodology: str
    checklist: list[str] = Field(default_factory=list)
    debate_stance_rules: str = ""
    evidence_priorities: list[str] = Field(default_factory=list)
    invalidation_focus: str = ""
    optional_model_override: str | None = None


class AgentRoleOverrideDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    custom_note: str = Field(default="", max_length=400)
    optional_model_override: str | None = Field(default=None, max_length=120)


class AgentStrategyPackDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    pack_id: str
    version: str
    display_name: str
    description: str
    changelog: str = ""
    recommended_debate_rounds: int
    builtin: bool
    fingerprint: str
    version_tag: str
    roles: dict[str, AgentRoleStrategyDTO]


class AgentStrategiesDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    active_pack_id: str
    active_version_tag: str
    role_labels: dict[str, str]
    role_overrides: dict[str, AgentRoleOverrideDTO] = Field(default_factory=dict)
    packs: list[AgentStrategyPackDTO] = Field(default_factory=list)


class AgentStrategyActivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack_id: str | None = None
    role_overrides: dict[str, AgentRoleOverrideDTO] | None = None


class AgentStrategyImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack: dict[str, object]
    activate: bool = True


class ScoringFactorSlotDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    factor_name: str
    calculator_id: str
    weight: int
    max_age_days: int
    params: dict[str, float | int | str | bool] = Field(default_factory=dict)


class ScoringStrategyDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    strategy_id: str
    version: str
    policy_version: str
    display_name: str
    description: str
    changelog: str = ""
    style: str
    builtin: bool
    fingerprint: str
    weights: dict[str, int]
    factors: list[ScoringFactorSlotDTO] = Field(default_factory=list)
    event_modifier: dict[str, object] = Field(default_factory=dict)
    neutral_anchor: float
    rating_thresholds: dict[str, float] = Field(default_factory=dict)
    coverage_caps: dict[str, object] = Field(default_factory=dict)
    deep_research_threshold: float
    risk_penalty_max: float
    hard_risk_policy_version: str


class ScoringStrategiesDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    active_strategy_id: str
    active_policy_version: str
    active_fingerprint: str
    registered_calculators: list[str] = Field(default_factory=list)
    strategies: list[ScoringStrategyDTO] = Field(default_factory=list)
    recomputed_count: int | None = None


class ScoringStrategyActivateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy_id: str = Field(min_length=1, max_length=64)


class ScoringStrategyImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy: dict[str, object]
    activate: bool = False


class ScoringShadowDiffRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_strategy_id: str | None = None
    candidate_spec: dict[str, object] | None = None
    baseline_strategy_id: str | None = None


class RatingDistributionDeltaDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    rating: str
    baseline_count: int
    candidate_count: int
    delta: int


class ShadowDiffMoverDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    ts_code: str
    name: str
    industry_name: str | None = None
    baseline_score: float
    candidate_score: float
    score_delta: float
    baseline_rank: int
    candidate_rank: int
    rank_delta: int
    baseline_rating: str
    candidate_rating: str


class ShadowDiffResultDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    baseline_strategy_id: str
    baseline_display_name: str
    candidate_strategy_id: str
    candidate_display_name: str
    total_evaluated: int
    rating_distribution: list[RatingDistributionDeltaDTO] = Field(default_factory=list)
    score_stats: dict[str, float] = Field(default_factory=dict)
    top30_overlap_count: int
    top30_entered: list[ShadowDiffMoverDTO] = Field(default_factory=list)
    top30_exited: list[ShadowDiffMoverDTO] = Field(default_factory=list)
    biggest_movers: list[ShadowDiffMoverDTO] = Field(default_factory=list)
