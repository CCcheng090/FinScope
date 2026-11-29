"""Shared domain contracts used by data, workflow, and UI modules."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator


class EventType(StrEnum):
    PRICE_ANOMALY = "price_anomaly"
    VOLUME_ANOMALY = "volume_anomaly"
    TREND_CHANGE = "trend_change"
    FINANCIAL_CHANGE = "financial_change"
    ANNOUNCEMENT = "announcement"
    NEWS = "news"
    SCORECARD_RESEARCH = "scorecard_research"


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SourceReference(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    source_id: str = Field(min_length=1)
    source_type: Literal["market", "financial", "announcement", "news", "demo"]
    title: str = Field(min_length=1)
    published_at: datetime
    url: HttpUrl | None = None
    excerpt: str = ""


class StockEvent(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: str = Field(min_length=1)
    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH|BJ)$")
    name: str = Field(min_length=1)
    event_type: EventType
    occurred_at: datetime
    detected_at: datetime = Field(default_factory=datetime.now)
    trigger_reason: str = Field(min_length=1)
    trigger_value: float | None = None
    source_ids: list[str] = Field(min_length=1)
    metadata: dict[str, str | int | float | bool | None] = Field(default_factory=dict)


class ClaimEvidence(BaseModel):
    """A single research claim and the source records that support it.

    ``AgentAssessment.claims`` remains available for existing callers and UI
    code.  New workflow code should populate this model so an audit can assess
    support at the claim level rather than treating one source as support for
    every statement in an assessment.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    claim_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{2,63}$")
    claim: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    upstream_claim_ids: list[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{2,63}$")]] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def lineage_must_be_acyclic_at_claim(self) -> "ClaimEvidence":
        if len(self.upstream_claim_ids) != len(set(self.upstream_claim_ids)):
            raise ValueError("duplicate upstream claim IDs are not allowed")
        if self.claim_id is not None and self.claim_id in self.upstream_claim_ids:
            raise ValueError("a claim cannot reference itself")
        return self


class AgentAssessment(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    agent_name: str = Field(min_length=1)
    stance: Literal["support", "risk", "audit", "neutral"]
    summary: str = Field(min_length=1)
    claims: list[str] = Field(default_factory=list)
    claim_evidence: list[ClaimEvidence] = Field(default_factory=list)
    evidence_ids: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    confidence: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def claim_evidence_must_reference_declared_claims(self) -> "AgentAssessment":
        """Keep the legacy claims list authoritative while adding granularity."""

        declared_claims = set(self.claims)
        unmapped_claims = [item.claim for item in self.claim_evidence if item.claim not in declared_claims]
        if unmapped_claims:
            raise ValueError("claim_evidence contains claims absent from claims")
        return self


class ResearchBrief(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    brief_id: str = Field(min_length=1)
    event: StockEvent
    assessments: list[AgentAssessment] = Field(min_length=1)
    final_summary: str = Field(min_length=1)
    risk_level: RiskLevel
    evidence_completeness: float = Field(ge=0, le=1)
    action: Literal["monitor", "review", "ignore"] = "monitor"
    generated_at: datetime = Field(default_factory=datetime.now)
    disclaimer: str = "仅用于研究辅助，不构成任何投资建议。"

    @model_validator(mode="after")
    def evidence_cannot_exceed_claim_coverage(self) -> "ResearchBrief":
        claims = [claim for item in self.assessments for claim in item.claims]
        evidence = {
            evidence_id
            for item in self.assessments
            for evidence_id in (
                *item.evidence_ids,
                *(
                    evidence_id
                    for claim in item.claim_evidence
                    for evidence_id in claim.evidence_ids
                ),
            )
        }
        if claims and self.evidence_completeness > 0 and not evidence:
            raise ValueError("positive evidence completeness requires evidence_ids")
        return self
