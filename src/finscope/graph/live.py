"""Real LangGraph orchestration for optional, source-constrained LLM analysis."""

from __future__ import annotations

from collections.abc import Iterable
from contextvars import ContextVar
from dataclasses import dataclass
from operator import add
from threading import Lock
from time import perf_counter
from typing import Annotated, Any, Literal, NotRequired, TypedDict

from finscope.agents.llm_nodes import make_llm_assessment_node, make_llm_synthesis_node
from finscope.agents.nodes import evidence_audit_node, event_analysis_node, research_brief_node, risk_level_node
from finscope.graph.errors import LLMUnavailableError, LLMWorkflowError
from finscope.graph.validation import validate_evidence_chain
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
from finscope.services.research_telemetry import (
    elapsed, emit_research_timing, update_research_context,
)
from finscope.services.runtime_settings import (
    is_reasoning_model,
    is_thinking_active,
    recommended_max_tokens,
)


class LiveWorkflowState(TypedDict):
    event: StockEvent
    sources: dict[str, SourceReference]
    assessments: Annotated[list[AgentAssessment], add]
    boundary: NotRequired[ScorecardResearchBoundary]
    risk_level: NotRequired[RiskLevel]
    evidence_completeness: NotRequired[float]
    final_summary: NotRequired[str]
    debate_round: NotRequired[int]
    max_debate_rounds: NotRequired[int]
    debate_stopped_reason: NotRequired[str]
    debate_continue: NotRequired[bool]
    executive_brief: NotRequired[ExecutiveBrief | None]
    debate_verdict: NotRequired[DebateVerdict | None]
    brief: NotRequired[ResearchBrief]


@dataclass(frozen=True, slots=True)
class LLMRuntimeConfig:
    api_key: str
    base_url: str
    model: str
    timeout_seconds: float = 180.0
    max_tokens: int = 8192
    thinking_mode: Literal["auto", "enabled", "disabled"] = "auto"
    debate_rounds: int = 2
    disable_thinking: bool | None = None
    role_instructions: dict[str, str] | None = None
    role_model_overrides: dict[str, str] | None = None
    strategy_version: str | None = None


def resolve_thinking_extra_body(
    *,
    base_url: str,
    model: str,
    thinking_mode: str = "auto",
    disable_thinking: bool | None = None,
) -> dict[str, Any] | None:
    """Resolve provider-specific thinking flags without suppressing reasoning models."""

    if disable_thinking is not None:
        return {"thinking": {"type": "disabled"}} if disable_thinking else None
    normalized_url = (base_url or "").lower()
    if "deepseek" not in normalized_url:
        return None
    mode = (thinking_mode or "auto").strip().lower()
    if mode == "disabled":
        return {"thinking": {"type": "disabled"}}
    if mode == "enabled":
        return {"thinking": {"type": "enabled"}}
    return (
        {"thinking": {"type": "enabled"}}
        if is_reasoning_model(model)
        else {"thinking": {"type": "disabled"}}
    )


def _round_claims(
    assessments: list[AgentAssessment], *, agent_name: str, debate_round: int,
) -> list[Any]:
    return [
        item
        for assessment in assessments
        if assessment.agent_name == agent_name and assessment.debate_round == debate_round
        for item in assessment.claim_evidence
        if item.claim_id is not None
    ]


_stage_times = ContextVar("stage_times", default=None)


def _timed_node(name, node):
    role, stage, count, round_no = name, "audit_stage", 3, None
    if name.endswith("_analyst"):
        stage, count = "analysts_stage", 3
    elif name.startswith(("bull_", "bear_")):
        round_no = 1 if name.endswith("opening") else int(name[-1])
        stage, count = f"debate_round_{round_no}", 2
        role = name.split("_")[0] + "_researcher"
    elif name == "research_manager":
        stage, count = "synthesis_stage", 1

    def run(state):
        if name.startswith("debate_moderator"):
            result = node(state)
            emit_research_timing(
                "debate_moderator_decision", completed_round=int(name[-1]),
                max_debate_rounds=state.get("max_debate_rounds", 2),
                debate_continue=result["debate_continue"],
                stopped_reason=None if result["debate_continue"] else result["debate_stopped_reason"],
            )
            return result
        start = perf_counter()
        outcome = "failed"
        try:
            result = node(state)
            outcome = "succeeded"
            return result
        finally:
            end = perf_counter()
            emit_research_timing("workflow_branch_completed", stage=stage, role=role,
                                 debate_round=round_no, duration_ms=(end - start) * 1000, outcome=outcome)
            tracker = _stage_times.get()
            if tracker:
                lock, stages = tracker
                with lock:
                    branches = stages.setdefault(stage, [])
                    branches.append((start, end, role))
                    if len(branches) == count:
                        wall = max(b[1] for b in branches) - min(b[0] for b in branches)
                        slowest = max(branches, key=lambda b: b[1] - b[0])[2]
                        emit_research_timing("workflow_stage_completed", stage=stage,
                                             branch_count=count, wall_duration_ms=wall * 1000,
                                             slowest_role=slowest)

    return run


def _make_debate_moderator_node(*, completed_round: int):
    """Deterministic convergence gate after a parallel debate round."""

    def node(state: LiveWorkflowState) -> dict[str, Any]:
        max_rounds = int(state.get("max_debate_rounds") or 2)
        assessments = state["assessments"]
        bull_claims = _round_claims(
            assessments, agent_name="bull_researcher", debate_round=completed_round,
        )
        bear_claims = _round_claims(
            assessments, agent_name="bear_researcher", debate_round=completed_round,
        )

        if completed_round >= max_rounds:
            reason = (
                "insufficient_upstream"
                if completed_round == 1 and not bull_claims and not bear_claims
                else "max_rounds"
            )
            return {
                "debate_round": completed_round,
                "debate_stopped_reason": reason,
                "debate_continue": False,
            }

        if not bull_claims and not bear_claims:
            return {
                "debate_round": completed_round,
                "debate_stopped_reason": "insufficient_upstream",
                "debate_continue": False,
            }

        if not bull_claims or not bear_claims:
            return {
                "debate_round": completed_round,
                "debate_stopped_reason": "converged",
                "debate_continue": False,
            }

        if completed_round >= 2:
            active_bull = [item for item in bull_claims if item.relation != "concede"]
            active_bear = [item for item in bear_claims if item.relation != "concede"]
            if not active_bull or not active_bear:
                return {
                    "debate_round": completed_round,
                    "debate_stopped_reason": "converged",
                    "debate_continue": False,
                }
            prev_sources = {
                eid
                for assessment in assessments
                if assessment.agent_name in {"bull_researcher", "bear_researcher"}
                and (assessment.debate_round or 0) < completed_round
                for item in assessment.claim_evidence
                for eid in item.evidence_ids
            }
            curr_sources = {
                eid
                for item in (*active_bull, *active_bear)
                for eid in item.evidence_ids
            }
            has_new_evidence = bool(curr_sources - prev_sources)
            has_rebuttal_clash = any(
                item.relation == "rebut" for item in (*active_bull, *active_bear)
            )
            if not has_new_evidence and not has_rebuttal_clash:
                return {
                    "debate_round": completed_round,
                    "debate_stopped_reason": "converged",
                    "debate_continue": False,
                }

        return {
            "debate_round": completed_round + 1,
            "debate_stopped_reason": "max_rounds",
            "debate_continue": True,
        }

    return node


class LiveResearchWorkflow:
    """Adversarial multi-round LangGraph workflow with deterministic evidence boundaries."""

    def __init__(
        self, *, client: Any, model: str, max_tokens: int = 8192,
        request_extra_body: dict[str, Any] | None = None,
        debate_rounds: int = 2,
        role_instructions: dict[str, str] | None = None,
        role_model_overrides: dict[str, str] | None = None,
        strategy_version: str | None = None,
        base_url: str = "",
        thinking_mode: str = "auto",
        disable_thinking: bool | None = None,
    ) -> None:
        self.client = client
        self.model = model
        # Respect the user-configured max_tokens ceiling without silent 1400/2400
        # truncation so modern reasoning models have headroom for thinking + JSON.
        self.max_tokens = max_tokens
        self.analyst_max_tokens = min(max_tokens, max(4096, max_tokens // 2))
        self.debate_max_tokens = max_tokens
        self.agent_max_tokens = self.analyst_max_tokens
        self.manager_max_tokens = max_tokens
        self.debate_rounds = min(3, max(1, int(debate_rounds)))
        self.request_extra_body = request_extra_body
        self.role_instructions = dict(role_instructions or {})
        self.role_model_overrides = {
            k: v.strip()
            for k, v in (role_model_overrides or {}).items()
            if isinstance(v, str) and v.strip()
        }
        self.strategy_version = strategy_version
        self._base_url = base_url
        self._thinking_mode = thinking_mode
        self._disable_thinking = disable_thinking
        self.graph = self._build_graph()

    def _model_for_role(self, role_name: str) -> str:
        return self.role_model_overrides.get(role_name, self.model)

    def _extra_body_for_role(self, role_name: str) -> dict[str, Any] | None:
        role_model = self._model_for_role(role_name)
        if role_model == self.model or not self._base_url:
            return self.request_extra_body
        return resolve_thinking_extra_body(
            base_url=self._base_url,
            model=role_model,
            thinking_mode=self._thinking_mode,
            disable_thinking=self._disable_thinking,
        )

    def _max_tokens_for_role(self, role_name: str) -> int:
        role_model = self._model_for_role(role_name)
        effective_mode = "disabled" if self._disable_thinking is True else self._thinking_mode
        thinking = is_thinking_active(model=role_model, thinking_mode=effective_mode)
        role_auto = recommended_max_tokens(
            model=role_model,
            thinking_mode=effective_mode,
            debate_rounds=self.debate_rounds,
        )
        ceiling = max(self.max_tokens, role_auto) if (thinking or role_model != self.model) else self.max_tokens
        if role_name == "research_manager":
            return ceiling
        if role_name in {"bull_researcher", "bear_researcher"}:
            return min(ceiling, max(10240, int(ceiling * 0.8))) if thinking else ceiling
        return min(ceiling, max(8192, int(ceiling * 0.65))) if thinking else min(ceiling, max(4096, ceiling // 2))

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
        request_extra_body = resolve_thinking_extra_body(
            base_url=config.base_url,
            model=config.model,
            thinking_mode=config.thinking_mode,
            disable_thinking=config.disable_thinking,
        )
        return cls(
            client=client,
            model=config.model,
            max_tokens=config.max_tokens,
            request_extra_body=request_extra_body,
            debate_rounds=config.debate_rounds,
            role_instructions=config.role_instructions,
            role_model_overrides=config.role_model_overrides,
            strategy_version=config.strategy_version,
            base_url=config.base_url,
            thinking_mode=config.thinking_mode,
            disable_thinking=config.disable_thinking,
        )

    def _build_graph(self):
        try:
            from langgraph.graph import END, START, StateGraph
        except ImportError as exc:
            raise LLMUnavailableError("LangGraph is not installed") from exc

        graph = StateGraph(LiveWorkflowState)
        graph.add_node("event_analysis", event_analysis_node)

        def add_node(name, node):
            graph.add_node(name, _timed_node(name, node))

        for node_name in ("technical_analyst", "fundamental_analyst", "news_event_analyst"):
            add_node(
                node_name,
                make_llm_assessment_node(
                    client=self.client,
                    model=self._model_for_role(node_name),
                    max_tokens=self._max_tokens_for_role(node_name),
                    agent_name=node_name,
                    stance="neutral",
                    request_extra_body=self._extra_body_for_role(node_name),
                    role_instruction_override=self.role_instructions.get(node_name),
                    strategy_version=self.strategy_version,
                ),
            )

        # Round 1: Parallel independent Bull & Bear opening theses
        add_node(
            "bull_opening",
            make_llm_assessment_node(
                client=self.client,
                model=self._model_for_role("bull_researcher"),
                max_tokens=self._max_tokens_for_role("bull_researcher"),
                agent_name="bull_researcher",
                stance="support",
                request_extra_body=self._extra_body_for_role("bull_researcher"),
                debate_round=1,
                debate_stage="opening",
                role_instruction_override=self.role_instructions.get("bull_researcher"),
                strategy_version=self.strategy_version,
            ),
        )
        add_node(
            "bear_opening",
            make_llm_assessment_node(
                client=self.client,
                model=self._model_for_role("bear_researcher"),
                max_tokens=self._max_tokens_for_role("bear_researcher"),
                agent_name="bear_researcher",
                stance="risk",
                request_extra_body=self._extra_body_for_role("bear_researcher"),
                debate_round=1,
                debate_stage="opening",
                role_instruction_override=self.role_instructions.get("bear_researcher"),
                strategy_version=self.strategy_version,
            ),
        )
        add_node("debate_moderator_r1", _make_debate_moderator_node(completed_round=1))

        # Round 2: Parallel cross-examination & rebuttals
        add_node(
            "bull_rebuttal_r2",
            make_llm_assessment_node(
                client=self.client,
                model=self._model_for_role("bull_researcher"),
                max_tokens=self._max_tokens_for_role("bull_researcher"),
                agent_name="bull_researcher",
                stance="support",
                request_extra_body=self._extra_body_for_role("bull_researcher"),
                debate_round=2,
                debate_stage="rebuttal",
                role_instruction_override=self.role_instructions.get("bull_researcher"),
                strategy_version=self.strategy_version,
            ),
        )
        add_node(
            "bear_rebuttal_r2",
            make_llm_assessment_node(
                client=self.client,
                model=self._model_for_role("bear_researcher"),
                max_tokens=self._max_tokens_for_role("bear_researcher"),
                agent_name="bear_researcher",
                stance="risk",
                request_extra_body=self._extra_body_for_role("bear_researcher"),
                debate_round=2,
                debate_stage="rebuttal",
                role_instruction_override=self.role_instructions.get("bear_researcher"),
                strategy_version=self.strategy_version,
            ),
        )
        add_node("debate_moderator_r2", _make_debate_moderator_node(completed_round=2))

        # Round 3 (optional deep debate): Parallel final cross-examination
        add_node(
            "bull_rebuttal_r3",
            make_llm_assessment_node(
                client=self.client,
                model=self._model_for_role("bull_researcher"),
                max_tokens=self._max_tokens_for_role("bull_researcher"),
                agent_name="bull_researcher",
                stance="support",
                request_extra_body=self._extra_body_for_role("bull_researcher"),
                debate_round=3,
                debate_stage="rebuttal",
                role_instruction_override=self.role_instructions.get("bull_researcher"),
                strategy_version=self.strategy_version,
            ),
        )
        add_node(
            "bear_rebuttal_r3",
            make_llm_assessment_node(
                client=self.client,
                model=self._model_for_role("bear_researcher"),
                max_tokens=self._max_tokens_for_role("bear_researcher"),
                agent_name="bear_researcher",
                stance="risk",
                request_extra_body=self._extra_body_for_role("bear_researcher"),
                debate_round=3,
                debate_stage="rebuttal",
                role_instruction_override=self.role_instructions.get("bear_researcher"),
                strategy_version=self.strategy_version,
            ),
        )
        add_node("debate_moderator_r3", _make_debate_moderator_node(completed_round=3))

        add_node(
            "research_manager",
            make_llm_synthesis_node(
                client=self.client,
                model=self._model_for_role("research_manager"),
                max_tokens=self._max_tokens_for_role("research_manager"),
                request_extra_body=self._extra_body_for_role("research_manager"),
                role_instruction_override=self.role_instructions.get("research_manager"),
                strategy_version=self.strategy_version,
            ),
        )
        add_node("evidence_audit", evidence_audit_node)
        add_node("set_risk_level", risk_level_node)
        add_node("research_brief", research_brief_node)

        # Edges: Specialists -> Parallel Opening -> Moderator R1 -> Optional R2 -> Moderator R2 -> Optional R3 -> Manager
        graph.add_edge(START, "event_analysis")
        graph.add_edge("event_analysis", "technical_analyst")
        graph.add_edge("event_analysis", "fundamental_analyst")
        graph.add_edge("event_analysis", "news_event_analyst")
        graph.add_edge(
            ["technical_analyst", "fundamental_analyst", "news_event_analyst"],
            "bull_opening",
        )
        graph.add_edge(
            ["technical_analyst", "fundamental_analyst", "news_event_analyst"],
            "bear_opening",
        )
        graph.add_edge(["bull_opening", "bear_opening"], "debate_moderator_r1")
        graph.add_conditional_edges(
            "debate_moderator_r1",
            lambda state: (
                ["bull_rebuttal_r2", "bear_rebuttal_r2"]
                if state.get("debate_continue")
                else ["research_manager"]
            ),
            ["bull_rebuttal_r2", "bear_rebuttal_r2", "research_manager"],
        )
        graph.add_edge(["bull_rebuttal_r2", "bear_rebuttal_r2"], "debate_moderator_r2")
        graph.add_conditional_edges(
            "debate_moderator_r2",
            lambda state: (
                ["bull_rebuttal_r3", "bear_rebuttal_r3"]
                if state.get("debate_continue")
                else ["research_manager"]
            ),
            ["bull_rebuttal_r3", "bear_rebuttal_r3", "research_manager"],
        )
        graph.add_edge(["bull_rebuttal_r3", "bear_rebuttal_r3"], "debate_moderator_r3")
        graph.add_edge("debate_moderator_r3", "research_manager")
        graph.add_edge("research_manager", "evidence_audit")
        graph.add_edge("evidence_audit", "set_risk_level")
        graph.add_edge("set_risk_level", "research_brief")
        graph.add_edge("research_brief", END)
        return graph.compile()

    def invoke(
        self, event: StockEvent, sources: Iterable[SourceReference], *,
        boundary: ScorecardResearchBoundary | None = None,
    ) -> ResearchBrief:
        start = perf_counter()
        token = _stage_times.set((Lock(), {}))
        update_research_context(strategy_version=getattr(self, "strategy_version", None),
                                requested_debate_rounds=getattr(self, "debate_rounds", 2))
        outcome = "failed"
        try:
            source_map = {source.source_id: source for source in sources}
            missing = set(event.source_ids) - set(source_map)
            if missing:
                missing_text = ", ".join(sorted(missing))
                raise ValueError(f"event references unknown source ids: {missing_text}")
            if boundary is not None:
                from finscope.graph.validation import validate_boundary_context

                validate_boundary_context(boundary, event, source_map)
            state: LiveWorkflowState = {
                "event": event,
                "sources": source_map,
                "assessments": [],
                "debate_round": 1,
                "max_debate_rounds": getattr(self, "debate_rounds", 2),
                "debate_stopped_reason": "max_rounds",
                "debate_continue": False,
            }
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
            outcome = "succeeded"
            return brief
        finally:
            _stage_times.reset(token)
            emit_research_timing("workflow_completed", outcome=outcome, duration_ms=elapsed(start))
