"""Persistent, source-backed facts used by later research scoring stages.

Facts deliberately distinguish unavailable data from a verified negative fact.
P1 stores these records but does not change the existing score policy yet.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .scoring import HardRiskFlag


class FactDomain(StrEnum):
    INDUSTRY = "industry"
    FINANCIAL = "financial"
    VALUATION = "valuation"
    EVENT = "event"
    HARD_RISK = "hard_risk"


class FactAvailability(StrEnum):
    AVAILABLE = "available"
    UNAVAILABLE = "unavailable"
    PERMISSION_DENIED = "permission_denied"
    STALE = "stale"
    NOT_COVERED = "not_covered"
    INVALID = "invalid"
    EMPTY = "empty"


class SourceStatus(BaseModel):
    """Safe endpoint status, never a raw provider exception or a secret."""

    model_config = ConfigDict(frozen=True)

    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH|BJ)$")
    domain: FactDomain
    provider: str = Field(min_length=1)
    endpoint: str = Field(min_length=1)
    availability: FactAvailability
    checked_at: datetime
    as_of: datetime | None = None
    source_ids: tuple[str, ...] = ()
    error_code: str | None = None

    @model_validator(mode="after")
    def status_has_consistent_evidence(self) -> "SourceStatus":
        if self.availability in {FactAvailability.AVAILABLE, FactAvailability.STALE}:
            if not self.source_ids:
                raise ValueError("available or stale source status requires source_ids")
        elif self.source_ids:
            raise ValueError("unavailable source status cannot claim source_ids")
        return self


class ValuationSnapshot(BaseModel):
    """Raw valuation facts, optionally enriched by an auditable peer contract.

    The optional contract fields intentionally keep old raw PE/PB records
    readable.  Their presence alone does not upgrade a legacy record into a
    scoring input: scoring also checks the exact method/version and its
    referenced immutable peer-evidence source.
    """

    model_config = ConfigDict(frozen=True)

    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH|BJ)$")
    as_of: datetime
    source_ids: tuple[str, ...] = ()
    pe_ttm: float | None = None
    pb: float | None = None
    pe_dynamic: float | None = None
    pe_static: float | None = None
    pb_mrq: float | None = None
    ps_mrq: float | None = None
    ps_ttm: float | None = None
    industry_name: str | None = None
    industry_pe_percentile: float | None = Field(default=None, ge=0, le=1)
    industry_pb_percentile: float | None = Field(default=None, ge=0, le=1)
    valuation_method: str | None = None
    valuation_method_version: str | None = None
    pe_peer_count: int | None = Field(default=None, ge=0)
    pb_peer_count: int | None = Field(default=None, ge=0)
    peer_evidence_source_id: str | None = None
    source_verified: bool = True

    @model_validator(mode="after")
    def verified_valuation_has_evidence(self) -> "ValuationSnapshot":
        if self.source_verified and any(value is not None for value in (self.pe_ttm, self.pb, self.pe_dynamic, self.pe_static, self.pb_mrq, self.ps_mrq, self.ps_ttm)) and not self.source_ids:
            raise ValueError("verified valuation values require source_ids")
        contract = (
            self.valuation_method,
            self.valuation_method_version,
            self.pe_peer_count,
            self.pb_peer_count,
            self.peer_evidence_source_id,
        )
        if any(item is not None for item in contract):
            if any(item is None for item in contract):
                raise ValueError("valuation peer contract must be complete when present")
            if self.peer_evidence_source_id not in self.source_ids:
                raise ValueError("peer evidence source must be cited by valuation snapshot")
        return self


class VerifiedEvent(BaseModel):
    """A source-backed event fact; no LLM-generated sentiment is stored here.

    ``severity`` is retained solely to read historical JSON records.  It is
    not an auditable scoring input.  A newly classified event must instead
    carry both a deterministic impact and the version of the rule that
    produced it, so a later review can reproduce why it affected a score.
    """

    model_config = ConfigDict(frozen=True)

    event_id: str = Field(min_length=1)
    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH|BJ)$")
    kind: str = Field(min_length=1)
    title: str = Field(min_length=1)
    occurred_at: datetime
    source_id: str = Field(min_length=1)
    verified: bool = True
    severity: str | None = None
    deterministic_impact: Literal["positive", "negative", "neutral"] | None = None
    impact_rule_version: str | None = None

    @model_validator(mode="after")
    def deterministic_impact_has_a_versioned_rule(self) -> "VerifiedEvent":
        has_impact = self.deterministic_impact is not None
        has_rule_version = self.impact_rule_version is not None
        if has_impact != has_rule_version:
            raise ValueError(
                "deterministic_impact and impact_rule_version must be provided together"
            )
        if has_rule_version and not self.impact_rule_version.strip():
            raise ValueError("impact_rule_version must not be blank")
        return self


class VerifiedRiskPenalty(BaseModel):
    """A finite, source-backed soft-risk deduction for deterministic scoring.

    This contract is deliberately narrower than a news item: a penalty cannot
    be created without a concrete source and an explicit verification marker.
    Hard-risk evidence is handled separately as an unconditional circuit
    breaker and must not be represented here as a second deduction.
    """

    model_config = ConfigDict(frozen=True)

    code: str = Field(min_length=1)
    label: str = Field(min_length=1)
    points: float = Field(ge=1, le=25)
    source_id: str = Field(min_length=1)
    verified: Literal[True] = True


class RiskCheckStatus(StrEnum):
    VERIFIED_PRESENT = "verified_present"
    VERIFIED_ABSENT = "verified_absent"
    NOT_COVERED = "not_covered"
    UNAVAILABLE = "unavailable"
    STALE = "stale"
    INVALID = "invalid"


class HardRiskCheck(BaseModel):
    """A checked risk scope, including the important 'not covered' state."""

    model_config = ConfigDict(frozen=True)

    risk_type: str = Field(min_length=1)
    status: RiskCheckStatus
    as_of: datetime
    source_ids: tuple[str, ...] = ()
    summary: str = Field(min_length=1)

    @model_validator(mode="after")
    def checked_status_has_sources(self) -> "HardRiskCheck":
        if self.status in {
            RiskCheckStatus.VERIFIED_PRESENT,
            RiskCheckStatus.VERIFIED_ABSENT,
            RiskCheckStatus.STALE,
        } and not self.source_ids:
            raise ValueError("verified or stale risk checks require source_ids")
        if self.status in {RiskCheckStatus.NOT_COVERED, RiskCheckStatus.UNAVAILABLE} and self.source_ids:
            raise ValueError("uncovered risk checks cannot claim source_ids")
        return self


class RiskSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True)

    ts_code: str = Field(pattern=r"^\d{6}\.(SZ|SH|BJ)$")
    as_of: datetime
    checks: tuple[HardRiskCheck, ...] = ()

    @property
    def active_flags(self) -> tuple[HardRiskFlag, ...]:
        return tuple(
            HardRiskFlag(
                code=item.risk_type, label=item.summary, source_id=item.source_ids[0]
            )
            for item in self.checks
            if item.status is RiskCheckStatus.VERIFIED_PRESENT
        )

    @property
    def source_ids(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(source_id for item in self.checks for source_id in item.source_ids))
