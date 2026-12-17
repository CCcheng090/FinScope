"""Versioned, pluggable deterministic scoring strategy specifications and registry.

Built-in strategies live in ``src/finscope/research/strategies/*.json``.  Adding a
new stock-scoring strategy only requires dropping in a versioned JSON spec (and,
optionally, registering a new pure calculator in ``DEFAULT_FACTOR_REGISTRY``).
Hard risk circuit-breakers and low-coverage caps remain immutable safety floors.
"""

from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from finscope.research.factors import DEFAULT_FACTOR_REGISTRY


STRATEGIES_DIR = Path(__file__).resolve().parent / "strategies"
DEFAULT_SCORING_STRATEGY_ID = "attention_v4_a_share_balanced"
BUILTIN_STYLE_STRATEGY_IDS: dict[str, str] = {
    "momentum": "attention_v4_short_momentum",
    "balanced": "attention_v4_a_share_balanced",
    "value": "attention_v4_value_lowvol",
}

CoreFactorName = Literal[
    "technical",
    "fundamental",
    "valuation",
    "liquidity_position",
    "risk_lowvol",
]


class FactorSlotSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    factor_name: CoreFactorName
    calculator_id: str = Field(min_length=1, max_length=64)
    weight: int = Field(ge=0, le=100)
    max_age_days: int = Field(ge=1, le=366)
    params: dict[str, float | int | str | bool] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_calculator_exists(self) -> "FactorSlotSpec":
        if self.calculator_id not in DEFAULT_FACTOR_REGISTRY.list_ids():
            raise ValueError(f"Unsupported factor calculator_id: {self.calculator_id}")
        return self


class EventModifierSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    calculator_id: str = Field(default="event_official_v1", min_length=1, max_length=64)
    step_delta: float = Field(default=8.0, ge=0.0, le=15.0)
    max_abs_delta: float = Field(default=15.0, ge=0.0, le=20.0)
    max_age_days: int = Field(default=30, ge=1, le=180)

    @model_validator(mode="after")
    def _validate_calculator_exists(self) -> "EventModifierSpec":
        if self.calculator_id not in DEFAULT_FACTOR_REGISTRY.list_ids():
            raise ValueError(f"Unsupported event calculator_id: {self.calculator_id}")
        return self


class RatingThresholdsSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    strong_bull: float = Field(default=75.0, ge=50.0, le=95.0)
    bull: float = Field(default=55.0, ge=40.0, le=85.0)
    neutral: float = Field(default=45.0, ge=25.0, le=70.0)
    bear: float = Field(default=25.0, ge=5.0, le=50.0)

    @model_validator(mode="after")
    def _must_be_strictly_descending(self) -> "RatingThresholdsSpec":
        if not (self.strong_bull > self.bull > self.neutral > self.bear >= 0):
            raise ValueError("rating_thresholds must satisfy strong_bull > bull > neutral > bear >= 0")
        return self


class CoverageCapsSpec(BaseModel):
    """Immutable safety floor preventing uncovered stocks from receiving high bull ratings."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    min_for_above_neutral: float = Field(default=0.50, ge=0.40, le=0.90)
    min_for_strong_bull: float = Field(default=0.75, ge=0.60, le=1.00)
    require_technical_for_above_neutral: bool = True

    @model_validator(mode="after")
    def _validate_ordering(self) -> "CoverageCapsSpec":
        if self.min_for_strong_bull < self.min_for_above_neutral:
            raise ValueError("min_for_strong_bull must be >= min_for_above_neutral")
        return self


class ScoringStrategySpec(BaseModel):
    """Declarative, versioned deterministic stock scoring specification."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    strategy_id: str = Field(pattern=r"^[a-z][a-z0-9_-]{2,48}$")
    version: str = Field(min_length=1, max_length=32)
    policy_version: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=400)
    changelog: str = Field(default="", max_length=400)
    style: Literal["balanced", "momentum", "value"] = "balanced"
    builtin: bool = True
    factors: tuple[FactorSlotSpec, ...]
    event_modifier: EventModifierSpec = Field(default_factory=EventModifierSpec)
    neutral_anchor: float = Field(default=50.0, ge=30.0, le=60.0)
    rating_thresholds: RatingThresholdsSpec = Field(default_factory=RatingThresholdsSpec)
    coverage_caps: CoverageCapsSpec = Field(default_factory=CoverageCapsSpec)
    deep_research_threshold: float = Field(default=55.0, ge=30.0, le=90.0)
    risk_penalty_max: float = Field(default=25.0, ge=0.0, le=25.0)
    hard_risk_policy_version: Literal["hard-risk-v1"] = "hard-risk-v1"

    @model_validator(mode="after")
    def _validate_factors(self) -> "ScoringStrategySpec":
        names = [slot.factor_name for slot in self.factors]
        if len(names) != len(set(names)):
            raise ValueError("duplicate factor_name in ScoringStrategySpec.factors")
        required = {"technical", "fundamental", "valuation"}
        if not required <= set(names):
            raise ValueError("ScoringStrategySpec must declare technical, fundamental, and valuation")
        total_weight = sum(slot.weight for slot in self.factors)
        if total_weight != 100:
            raise ValueError(f"ScoringStrategySpec factor weights must sum to 100 (got {total_weight})")
        return self

    def factor_slot(self, name: CoreFactorName) -> FactorSlotSpec:
        for slot in self.factors:
            if slot.factor_name == name:
                return slot
        raise KeyError(name)

    def weight_map(self) -> dict[str, int]:
        return {slot.factor_name: slot.weight for slot in self.factors}

    @property
    def fingerprint(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json", exclude={"builtin"}),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return sha256(canonical.encode("utf-8")).hexdigest()[:16]


def load_builtin_scoring_strategies() -> dict[str, ScoringStrategySpec]:
    """Load and validate all repository-shipped deterministic scoring strategies."""

    specs: dict[str, ScoringStrategySpec] = {}
    if not STRATEGIES_DIR.exists():
        return specs
    for path in sorted(STRATEGIES_DIR.glob("*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        raw["builtin"] = True
        spec = ScoringStrategySpec.model_validate(raw)
        specs[spec.strategy_id] = spec
    return specs


@lru_cache(maxsize=1)
def _cached_builtin_scoring_strategies() -> dict[str, ScoringStrategySpec]:
    return load_builtin_scoring_strategies()


def get_builtin_strategy_for_style(style: str) -> ScoringStrategySpec:
    """Resolve the single backtest-validated v4 strategy for short/medium/long style."""

    specs = _cached_builtin_scoring_strategies()
    strategy_id = BUILTIN_STYLE_STRATEGY_IDS.get(style, DEFAULT_SCORING_STRATEGY_ID)
    if strategy_id in specs:
        return specs[strategy_id]
    return specs[DEFAULT_SCORING_STRATEGY_ID]
