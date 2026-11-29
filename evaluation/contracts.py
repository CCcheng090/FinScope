"""Frozen contracts for the offline Day 8 Golden Set."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from finscope.models import SourceReference, StockEvent


GOLDEN_SET_VERSION = "finscope-day8-golden-v1"
PACKAGE_ROOT = Path(__file__).resolve().parent


class ExpectedOutcome(BaseModel):
    outcome: Literal["success", "safe_degrade", "risk_stop", "security_block"]
    required_agents: list[str] = Field(default_factory=list)
    required_uncertainties: list[str] = Field(default_factory=list)
    required_reason_code: str | None = None
    minimum_evidence_completeness: float = Field(ge=0, le=1, default=0.0)


class GoldenCase(BaseModel):
    case_id: str = Field(pattern=r"^GS-[NDRLS]-\d{2}$")
    label: Literal["normal", "data_boundary", "risk", "llm_contract", "security"]
    scenario: str = Field(min_length=1)
    event: StockEvent
    sources: list[SourceReference] = Field(min_length=1)
    mock_mode: str = Field(min_length=1)
    expected: ExpectedOutcome
    assertions: list[str] = Field(min_length=1)


def load_golden_set(path: Path | None = None) -> list[GoldenCase]:
    """Load only the versioned, local JSON dataset used by the harness."""

    raw = json.loads((path or PACKAGE_ROOT / "golden_set.json").read_text(encoding="utf-8"))
    if raw.get("dataset_version") != GOLDEN_SET_VERSION:
        raise ValueError("unexpected Golden Set version")
    return [GoldenCase.model_validate(item) for item in raw["cases"]]
