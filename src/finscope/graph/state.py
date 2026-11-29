"""Shared workflow state with a LangGraph-compatible node contract."""

from __future__ import annotations

from collections.abc import Callable
from typing import NotRequired, TypedDict

from finscope.models import AgentAssessment, ResearchBrief, RiskLevel, SourceReference, StockEvent
from finscope.research.contracts import ScorecardResearchBoundary


class WorkflowState(TypedDict):
    event: StockEvent
    sources: dict[str, SourceReference]
    assessments: list[AgentAssessment]
    boundary: NotRequired[ScorecardResearchBoundary]
    risk_level: NotRequired[RiskLevel]
    evidence_completeness: NotRequired[float]
    final_summary: NotRequired[str]
    brief: NotRequired[ResearchBrief]


class NodeUpdate(TypedDict, total=False):
    assessments: list[AgentAssessment]
    risk_level: RiskLevel
    evidence_completeness: float
    final_summary: str
    brief: ResearchBrief


AgentNode = Callable[[WorkflowState], NodeUpdate]
