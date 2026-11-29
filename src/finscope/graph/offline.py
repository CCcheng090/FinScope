"""Pure-Python orchestration for offline development and demonstrations."""

from __future__ import annotations

from collections.abc import Iterable

from finscope.agents.nodes import (
    evidence_audit_node,
    event_analysis_node,
    research_brief_node,
    risk_challenge_node,
    supporting_case_node,
)
from finscope.graph.state import AgentNode, NodeUpdate, WorkflowState
from finscope.models import ResearchBrief, SourceReference, StockEvent
from finscope.graph.validation import validate_evidence_chain


DEFAULT_NODES: tuple[AgentNode, ...] = (
    event_analysis_node,
    supporting_case_node,
    risk_challenge_node,
    evidence_audit_node,
    research_brief_node,
)


def _build_state(event: StockEvent, sources: Iterable[SourceReference]) -> WorkflowState:
    source_map = {source.source_id: source for source in sources}
    missing = set(event.source_ids) - set(source_map)
    if missing:
        missing_text = ", ".join(sorted(missing))
        raise ValueError(f"event references unknown source ids: {missing_text}")
    return {"event": event, "sources": source_map, "assessments": []}


def _apply_update(state: WorkflowState, update: NodeUpdate) -> None:
    if "assessments" in update:
        state["assessments"].extend(update["assessments"])
    for key in ("risk_level", "evidence_completeness", "final_summary", "brief"):
        if key in update:
            state[key] = update[key]  # type: ignore[literal-required]


class OfflineResearchWorkflow:
    """Sequential executor whose nodes can later be reused in LangGraph."""

    def __init__(self, nodes: Iterable[AgentNode] = DEFAULT_NODES) -> None:
        self.nodes = tuple(nodes)

    def invoke(
        self,
        event: StockEvent,
        sources: Iterable[SourceReference],
    ) -> ResearchBrief:
        state = _build_state(event, sources)
        for node in self.nodes:
            _apply_update(state, node(state))

        brief = state.get("brief")
        if brief is None:
            raise RuntimeError("workflow completed without producing a ResearchBrief")
        validate_evidence_chain(state["sources"], brief)
        return brief


def run_offline_workflow(
    event: StockEvent,
    sources: Iterable[SourceReference],
) -> ResearchBrief:
    """Convenience entry point for the day-one offline workflow."""

    return OfflineResearchWorkflow().invoke(event, sources)
