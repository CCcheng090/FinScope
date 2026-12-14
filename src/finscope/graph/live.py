"""Real LangGraph orchestration for optional, source-constrained LLM analysis."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from operator import add
from typing import Annotated, Any, NotRequired, TypedDict

from finscope.agents.llm_nodes import make_llm_assessment_node, make_llm_synthesis_node
from finscope.agents.nodes import evidence_audit_node, event_analysis_node, research_brief_node, risk_level_node
from finscope.graph.errors import LLMUnavailableError, LLMWorkflowError
from finscope.graph.validation import validate_evidence_chain
from finscope.models import AgentAssessment, ResearchBrief, RiskLevel, SourceReference, StockEvent
from finscope.research.contracts import ScorecardResearchBoundary


class LiveWorkflowState(TypedDict):
    event: StockEvent
    sources: dict[str, SourceReference]
    assessments: Annotated[list[AgentAssessment], add]
    boundary: NotRequired[ScorecardResearchBoundary]
    risk_level: NotRequired[RiskLevel]
    evidence_completeness: NotRequired[float]
    final_summary: NotRequired[str]
    brief: NotRequired[ResearchBrief]


@dataclass(frozen=True, slots=True)
class LLMRuntimeConfig:
    api_key: str
    base_url: str
    model: str
    timeout_seconds: float = 90.0
    max_tokens: int = 4096
    disable_thinking: bool | None = None


class LiveResearchWorkflow:
    """TradingAgents-Lite graph with deterministic facts and constrained roles."""

    def __init__(
        self, *, client: Any, model: str, max_tokens: int = 4096,
        request_extra_body: dict[str, Any] | None = None,
    ) -> None:
        self.client = client
        self.model = model
        # The UI contract limits each specialist to two short findings.  A
        # 4k-token cap per role makes a six-role workflow needlessly slow and
        # expensive, while adding no usable evidence.  The configured maximum
        # remains an upper bound, not a target.
        self.max_tokens = max_tokens
        self.agent_max_tokens = min(max_tokens, 1400)
        self.manager_max_tokens = min(max_tokens, 2400)
        self.request_extra_body = request_extra_body
        self.graph = self._build_graph()

    @classmethod
    def from_openai(cls, config: LLMRuntimeConfig) -> "LiveResearchWorkflow":
        if not config.api_key.strip():
            raise LLMUnavailableError("LLM API key is not configured")
        try:
            from openai import OpenAI

            client = OpenAI(
                api_key=config.api_key,
                base_url=config.base_url,
                timeout=config.timeout_seconds,
                max_retries=0,
            )
        except Exception as exc:
            raise LLMUnavailableError("LLM client is unavailable") from exc
        disable_thinking = (
            config.disable_thinking
            if config.disable_thinking is not None
            else "deepseek" in config.base_url.lower()
        )
        return cls(
            client=client, model=config.model, max_tokens=config.max_tokens,
            request_extra_body={"thinking": {"type": "disabled"}} if disable_thinking else None,
        )

    def _build_graph(self):
        try:
            from langgraph.graph import END, START, StateGraph
        except ImportError as exc:
            raise LLMUnavailableError("LangGraph is not installed") from exc

        graph = StateGraph(LiveWorkflowState)
        graph.add_node("event_analysis", event_analysis_node)
        for node_name in ("technical_analyst", "fundamental_analyst", "news_event_analyst"):
            graph.add_node(
                node_name,
                make_llm_assessment_node(
                    client=self.client, model=self.model, max_tokens=self.agent_max_tokens,
                    agent_name=node_name, stance="neutral",
                    request_extra_body=self.request_extra_body,
                ),
            )
        graph.add_node(
            "bull_researcher",
            make_llm_assessment_node(
                client=self.client, model=self.model, max_tokens=self.agent_max_tokens,
                agent_name="bull_researcher", stance="support",
                request_extra_body=self.request_extra_body,
            ),
        )
        graph.add_node(
            "bear_researcher",
            make_llm_assessment_node(
                client=self.client, model=self.model, max_tokens=self.agent_max_tokens,
                agent_name="bear_researcher", stance="risk",
                request_extra_body=self.request_extra_body,
            ),
        )
        graph.add_node(
            "research_manager",
            make_llm_synthesis_node(
                client=self.client, model=self.model, max_tokens=self.manager_max_tokens,
                request_extra_body=self.request_extra_body,
            ),
        )
        graph.add_node("evidence_audit", evidence_audit_node)
        graph.add_node("set_risk_level", risk_level_node)
        graph.add_node("research_brief", research_brief_node)
        graph.add_edge(START, "event_analysis")
        graph.add_edge("event_analysis", "technical_analyst")
        graph.add_edge("event_analysis", "fundamental_analyst")
        graph.add_edge("event_analysis", "news_event_analyst")
        graph.add_edge(
            ["technical_analyst", "fundamental_analyst", "news_event_analyst"],
            "bull_researcher",
        )
        graph.add_edge("bull_researcher", "bear_researcher")
        graph.add_edge("bear_researcher", "research_manager")
        graph.add_edge("research_manager", "evidence_audit")
        graph.add_edge("evidence_audit", "set_risk_level")
        graph.add_edge("set_risk_level", "research_brief")
        graph.add_edge("research_brief", END)
        return graph.compile()

    def invoke(
        self, event: StockEvent, sources: Iterable[SourceReference], *,
        boundary: ScorecardResearchBoundary | None = None,
    ) -> ResearchBrief:
        source_map = {source.source_id: source for source in sources}
        missing = set(event.source_ids) - set(source_map)
        if missing:
            missing_text = ", ".join(sorted(missing))
            raise ValueError(f"event references unknown source ids: {missing_text}")
        if boundary is not None:
            from finscope.graph.validation import validate_boundary_context

            validate_boundary_context(boundary, event, source_map)
        state: LiveWorkflowState = {"event": event, "sources": source_map, "assessments": []}
        if boundary is not None:
            state["boundary"] = boundary
        result = self.graph.invoke(state)
        brief = result.get("brief")
        if not isinstance(brief, ResearchBrief):
            raise LLMWorkflowError("LLM workflow completed without a research brief")
        try:
            validate_evidence_chain(source_map, brief, boundary=boundary)
        except ValueError as exc:
            # Validation failures here originate from generated structured
            # output.  Keep them in the LLM error family so UI callers do not
            # mislabel them as unavailable market data.
            from finscope.graph.errors import LLMOutputError

            raise LLMOutputError(
                "LLM research brief violates the structured evidence contract"
            ) from exc
        return brief
