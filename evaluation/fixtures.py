"""Pure fixtures for evaluation cases; deliberately no configuration or I/O."""

from __future__ import annotations

from finscope.graph.state import WorkflowState

from .contracts import GoldenCase, load_golden_set


def build_case_state(case_id: str) -> tuple[GoldenCase, WorkflowState]:
    """Return a frozen Golden Set case and fresh in-memory workflow state."""

    case = next((item for item in load_golden_set() if item.case_id == case_id), None)
    if case is None:
        raise KeyError(f"unknown evaluation case: {case_id}")
    return case, {
        "event": case.event,
        "sources": {source.source_id: source for source in case.sources},
        "assessments": [],
    }
