"""Workflow state and lazily loaded offline orchestration."""

from collections.abc import Iterable
from typing import TYPE_CHECKING

from finscope.graph.state import AgentNode, NodeUpdate, WorkflowState
from finscope.models import ResearchBrief, SourceReference, StockEvent

if TYPE_CHECKING:
    from finscope.graph.offline import OfflineResearchWorkflow


def run_offline_workflow(
    event: StockEvent,
    sources: Iterable[SourceReference],
) -> ResearchBrief:
    """Load the executor lazily so node modules can import state safely."""

    from finscope.graph.offline import run_offline_workflow as invoke

    return invoke(event, sources)


def __getattr__(name: str):
    if name == "OfflineResearchWorkflow":
        from finscope.graph.offline import OfflineResearchWorkflow

        return OfflineResearchWorkflow
    if name == "LiveResearchWorkflow":
        from finscope.graph.live import LiveResearchWorkflow

        return LiveResearchWorkflow
    raise AttributeError(name)

__all__ = [
    "AgentNode",
    "NodeUpdate",
    "WorkflowState",
    "OfflineResearchWorkflow",
    "LiveResearchWorkflow",
    "run_offline_workflow",
]
