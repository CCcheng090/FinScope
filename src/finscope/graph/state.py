"""Shared workflow state with a LangGraph-compatible node contract."""

from __future__ import annotations

from collections.abc import Callable
from typing import NotRequired, TypedDict

from finscope.models import (
    AgentAssessment,
    DebateVerdict,
    ExecutiveBrief,
    ResearchBrief,
    RiskLevel,
    SourceReference,
    StockEvent,
)
from finscope.research.contracts import ScorecardResearchBoundary


class WorkflowState(TypedDict):
    event: StockEvent
    sources: dict[str, SourceReference]
    assessments: list[AgentAssessment]
    boundary: NotRequired[ScorecardResearchBoundary]
    risk_level: NotRequired[RiskLevel]
    evidence_completeness: NotRequired[float]
    final_summary: NotRequired[str]
    debate_round: NotRequired[int]
    max_debate_rounds: NotRequired[int]
    debate_stopped_reason: NotRequired[str]
    debate_complete: NotRequired[bool]
    debate_stop_detail: NotRequired[str | None]
    debate_affected_roles: NotRequired[list[str]]
    debate_last_complete_round: NotRequired[int]
    executive_brief: NotRequired[ExecutiveBrief | None]
    debate_verdict: NotRequired[DebateVerdict | None]
    brief: NotRequired[ResearchBrief]


class NodeUpdate(TypedDict, total=False):
    assessments: list[AgentAssessment]
    risk_level: RiskLevel
    evidence_completeness: float
    final_summary: str
    debate_round: int
    max_debate_rounds: int
    debate_stopped_reason: str
    debate_complete: NotRequired[bool]
    debate_stop_detail: NotRequired[str | None]
    debate_affected_roles: NotRequired[list[str]]
    debate_last_complete_round: NotRequired[int]
    executive_brief: ExecutiveBrief | None
    debate_verdict: DebateVerdict | None
    brief: ResearchBrief


AgentNode = Callable[[WorkflowState], NodeUpdate]
