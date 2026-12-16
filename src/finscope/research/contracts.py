"""Immutable boundary contracts between deterministic scoring and LLM research.

The scorecard is a deterministic decision record.  This module makes that
record explicit at the LLM boundary so generated prose cannot silently change
scores, coverage, factor weights, or risk circuit-breakers.
"""

from __future__ import annotations

from hashlib import sha256
import json
from typing import Mapping

from pydantic import BaseModel, ConfigDict, Field, model_validator

from finscope.models import SourceReference

from .scoring import ResearchScorecard


def _distinct_sorted(values: tuple[str, ...] | list[str]) -> tuple[str, ...]:
    return tuple(sorted({item.strip() for item in values if item and item.strip()}))


def _canonical_supplemental_sources(
    values: Mapping[str, tuple[str, ...] | list[str]] | None,
) -> dict[str, tuple[str, ...]]:
    """Normalize supplemental grants before they enter an immutable digest."""

    return {
        agent_name.strip(): _distinct_sorted(source_ids)
        for agent_name, source_ids in sorted((values or {}).items())
        if agent_name and agent_name.strip() and _distinct_sorted(source_ids)
    }


class ScorecardResearchBoundary(BaseModel):
    """Frozen, reproducible scorecard context supplied to every LLM role."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    scorecard: ResearchScorecard
    scorecard_id: str = Field(min_length=1)
    resolved_source_ids: tuple[str, ...] = ()
    unresolved_source_ids: tuple[str, ...] = ()
    supplemental_source_ids_by_agent: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    data_gaps: tuple[str, ...] = ()
    fingerprint: str = Field(min_length=64, max_length=64)

    @classmethod
    def create(
        cls,
        *,
        scorecard: ResearchScorecard,
        scorecard_id: str,
        resolved_source_ids: tuple[str, ...] | list[str] = (),
        unresolved_source_ids: tuple[str, ...] | list[str] = (),
        supplemental_source_ids_by_agent: Mapping[str, tuple[str, ...] | list[str]] | None = None,
        data_gaps: tuple[str, ...] | list[str] = (),
    ) -> "ScorecardResearchBoundary":
        resolved = _distinct_sorted(resolved_source_ids)
        unresolved = _distinct_sorted(unresolved_source_ids)
        supplemental = _canonical_supplemental_sources(supplemental_source_ids_by_agent)
        gaps = tuple(sorted({item.strip() for item in data_gaps if item and item.strip()}))
        payload = cls._canonical_payload(
            scorecard=scorecard, scorecard_id=scorecard_id,
            resolved_source_ids=resolved, unresolved_source_ids=unresolved,
            supplemental_source_ids_by_agent=supplemental, data_gaps=gaps,
        )
        return cls(**payload, fingerprint=cls._fingerprint_for(payload))

    @staticmethod
    def _canonical_payload(
        *, scorecard: ResearchScorecard, scorecard_id: str,
        resolved_source_ids: tuple[str, ...], unresolved_source_ids: tuple[str, ...],
        supplemental_source_ids_by_agent: Mapping[str, tuple[str, ...]],
        data_gaps: tuple[str, ...],
    ) -> dict[str, object]:
        return {
            "scorecard": scorecard.model_dump(mode="json"),
            "scorecard_id": scorecard_id,
            "resolved_source_ids": resolved_source_ids,
            "unresolved_source_ids": unresolved_source_ids,
            "supplemental_source_ids_by_agent": dict(supplemental_source_ids_by_agent),
            "data_gaps": data_gaps,
        }

    @staticmethod
    def _fingerprint_for(payload: Mapping[str, object]) -> str:
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return sha256(canonical.encode("utf-8")).hexdigest()

    @model_validator(mode="after")
    def fingerprint_must_match_exact_snapshot(self) -> "ScorecardResearchBoundary":
        expected = self._fingerprint_for(self._canonical_payload(
            scorecard=self.scorecard, scorecard_id=self.scorecard_id,
            resolved_source_ids=self.resolved_source_ids,
            unresolved_source_ids=self.unresolved_source_ids,
            supplemental_source_ids_by_agent=self.supplemental_source_ids_by_agent,
            data_gaps=self.data_gaps,
        ))
        if self.fingerprint != expected:
            raise ValueError("scorecard boundary fingerprint does not match its frozen snapshot")
        overlap = set(self.resolved_source_ids) & set(self.unresolved_source_ids)
        if overlap:
            raise ValueError("scorecard boundary source cannot be both resolved and unresolved")
        supplemental_ids = {
            source_id
            for source_ids in self.supplemental_source_ids_by_agent.values()
            for source_id in source_ids
        }
        if not supplemental_ids <= set(self.resolved_source_ids):
            raise ValueError("supplemental boundary sources must be resolved frozen sources")
        return self

    def _ensure_frozen_snapshot(self) -> None:
        """Reject deep mutations Pydantic cannot prevent on nested mappings."""

        expected = self._fingerprint_for(self._canonical_payload(
            scorecard=self.scorecard, scorecard_id=self.scorecard_id,
            resolved_source_ids=self.resolved_source_ids,
            unresolved_source_ids=self.unresolved_source_ids,
            supplemental_source_ids_by_agent=_canonical_supplemental_sources(
                self.supplemental_source_ids_by_agent
            ),
            data_gaps=self.data_gaps,
        ))
        if self.fingerprint != expected:
            raise ValueError("scorecard boundary fingerprint does not match its frozen snapshot")

    def compact_snapshot(self) -> dict[str, object]:
        """Return immutable, compact deterministic facts safe for every prompt."""

        self._ensure_frozen_snapshot()

        return {
            "scorecard_id": self.scorecard_id,
            "fingerprint": self.fingerprint,
            "ts_code": self.scorecard.ts_code,
            "as_of": self.scorecard.as_of.isoformat(),
            "score": self.scorecard.score,
            "base_score": self.scorecard.base_score,
            "rating": self.scorecard.rating.value,
            "coverage_rate": self.scorecard.coverage_rate,
            "style": self.scorecard.style.value,
            "industry_kind": self.scorecard.industry_kind.value,
            "factor_states": {
                name: getattr(status, "value", str(status))
                for name, status in self.scorecard.factor_statuses.items()
            },
            "factor_weights": {
                name: details.get("weight")
                for name, details in self.scorecard.factor_details.items()
            },
            "risk_penalty": self.scorecard.risk_penalty,
            "risk_penalty_source_ids": list(self.scorecard.risk_penalty_source_ids),
            "hard_risk_triggered": self.scorecard.hard_risk_triggered,
            "hard_risk_flags": [item.model_dump(mode="json") for item in self.scorecard.hard_risk_flags],
            "data_gaps": list(self.data_gaps),
            "risk_not_covered": list(self.scorecard.risk_not_covered),
            "resolved_source_ids": list(self.resolved_source_ids),
            "unresolved_source_ids": list(self.unresolved_source_ids),
            "supplemental_source_ids_by_agent": {
                name: list(source_ids)
                for name, source_ids in self.supplemental_source_ids_by_agent.items()
            },
        }

    def derived_source_id(self) -> str:
        """Return the sole synthetic source ID representing this scorecard."""

        card = self.scorecard
        return (
            f"derived-scorecard-{card.ts_code}-{card.as_of:%Y%m%d%H%M%S}-"
            f"{card.style.value}"
        )

    def expected_event_source_ids(self) -> tuple[str, ...]:
        """Return the exact, ordered source snapshot bound to the event."""

        self._ensure_frozen_snapshot()
        return (self.derived_source_id(), *self.resolved_source_ids)

    def frozen_evidence_ids(self) -> frozenset[str]:
        """All and only source identifiers that this research run may cite."""

        self._ensure_frozen_snapshot()
        return frozenset(self.expected_event_source_ids())

    def allowed_source_ids_for(
        self, agent_name: str, sources: Mapping[str, SourceReference]
    ) -> tuple[str, ...]:
        """Limit specialists to their deterministic factor domain.

        Debate and manager roles see every resolved raw source in the frozen
        snapshot (plus the separate frozen scorecard payload); specialists see
        only their own factor domain.  Extra entries in a caller's source map
        never become available evidence.
        """

        self._ensure_frozen_snapshot()
        details = self.scorecard.factor_details
        def factor_sources(*names: str) -> set[str]:
            return {
                str(source_id)
                for name in names
                for source_id in details.get(name, {}).get("source_ids", ())
            }

        if agent_name == "technical_analyst":
            allowed = factor_sources("technical", "liquidity_position", "risk_lowvol") | set(
                self.supplemental_source_ids_by_agent.get(agent_name, ())
            )
        elif agent_name == "fundamental_analyst":
            allowed = factor_sources("fundamental", "valuation") | set(
                self.supplemental_source_ids_by_agent.get(agent_name, ())
            )
        elif agent_name == "news_event_analyst":
            # The final intersection below still restricts this to resolved,
            # frozen sources.  The explicit grant adds the derived packet and
            # its raw cached references without removing legacy frozen news.
            allowed = factor_sources("event") | {
                source_id for source_id, source in sources.items()
                if source.source_type in {"announcement", "news"}
            } | set(
                self.supplemental_source_ids_by_agent.get(agent_name, ())
            )
        else:
            allowed = set(self.resolved_source_ids)
        return tuple(source_id for source_id in sources if source_id in allowed and source_id in self.resolved_source_ids)
