import json
import threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from finscope.config import Settings
from finscope.data import DemoProvider
from finscope.graph.errors import LLMOutputError, LLMRequestError
from finscope.graph.live import LiveResearchWorkflow
from finscope.graph.validation import validate_evidence_chain
from finscope.models import AgentAssessment, ClaimEvidence, EventType, ResearchBrief, RiskLevel, SourceReference, StockEvent
from finscope.services import run_provider_pipeline


class _RoleAwareClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=self)
        self.roles: list[str] = []
        self._lock = threading.Lock()

    def create(self, **kwargs):
        request = json.loads(kwargs["messages"][-1]["content"])
        role = request.get("role", "llm_synthesizer")
        source_alias = request["allowed_source_ids"][0]
        with self._lock:
            self.roles.append(role)
        if role == "llm_synthesizer":
            payload = {
                "final_summary": "关键事实：事件已触发；分歧：可持续性待验证；缺失：后续披露。",
                "key_facts": [{"claim": "事件已由来源记录确认。", "evidence_ids": [source_alias], "upstream_claim_ids": ["C1"]}],
                "disagreement": "支持与风险观点对持续性判断不同。",
                "data_gaps": ["缺少后续公告"],
                "confidence": 0.7,
            }
            message = SimpleNamespace(content=json.dumps(payload, ensure_ascii=False))
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])
        claim = "该事件值得研究。" if role == "bull_researcher" else "现有证据不能预测价格。"
        finding = {"claim": claim, "evidence_ids": [source_alias]}
        if role in {"bull_researcher", "bear_researcher"}:
            upstream = request["upstream_claims"]
            domain = next(c for c in upstream if c["agent_name"] == "technical_analyst")
            finding.update(upstream_claim_ids=[domain["claim_id"]], relation="open")
            if request["debate_stage"] == "rebuttal":
                other = "bear_researcher" if role == "bull_researcher" else "bull_researcher"
                target = next(c for c in upstream if c["agent_name"] == other)
                finding.update(target_claim_ids=[target["claim_id"]], relation="rebut")
        payload = {
            "summary": claim,
            "findings": [finding],
            "uncertainties": ["仍需后续来源"],
            "confidence": 0.7,
        }
        message = SimpleNamespace(content=json.dumps(payload, ensure_ascii=False))
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _event_and_source():
    source = SourceReference(
        source_id="source-1", source_type="announcement", title="减持计划公告",
        published_at=datetime(2026, 7, 22), excerpt="股东拟减持部分股份。",
    )
    event = StockEvent(
        event_id="evt-live", ts_code="000001.SZ", name="示例公司",
        event_type=EventType.ANNOUNCEMENT, occurred_at=datetime(2026, 7, 22),
        trigger_reason="检测到减持公告", source_ids=[source.source_id],
    )
    return event, source


def test_real_langgraph_combines_specialists_debate_and_audits_evidence() -> None:
    client = _RoleAwareClient()
    event, source = _event_and_source()

    brief = LiveResearchWorkflow(client=client, model="fake-model").invoke(event, [source])

    names = {item.agent_name for item in brief.assessments}
    assert {"event_analysis", "technical_analyst", "fundamental_analyst", "news_event_analyst", "bull_researcher", "bear_researcher", "evidence_audit"} <= names
    assert set(client.roles) == {"technical_analyst", "fundamental_analyst", "news_event_analyst", "bull_researcher", "bear_researcher", "llm_synthesizer"}
    assert "关键事实" in brief.final_summary
    assert brief.evidence_completeness == 1.0
    assert brief.risk_level == RiskLevel.HIGH
    assert brief.action == "review"


def test_provider_pipeline_falls_back_per_event_on_llm_error() -> None:
    provider = DemoProvider.from_json(Path(__file__).parents[1] / "data" / "demo" / "market_snapshot.json")

    def failing_runner(*_):
        raise LLMRequestError("safe failure")

    result = run_provider_pipeline(provider, workflow_runner=failing_runner)

    assert result.briefs
    assert result.analysis_mode == "llm_fallback"
    assert result.llm_fallbacks == len(result.briefs)
    assert all("llm_" not in item.agent_name for brief in result.briefs for item in brief.assessments)


def test_claim_level_unknown_evidence_is_rejected() -> None:
    event, source = _event_and_source()
    claim = "一条主张"
    assessment = AgentAssessment(
        agent_name="test", stance="neutral", summary="测试", claims=[claim],
        claim_evidence=[ClaimEvidence(claim=claim, evidence_ids=["fake-id"])],
        confidence=0.5,
    )
    brief = ResearchBrief(
        brief_id="brief-test", event=event, assessments=[assessment],
        final_summary="测试结论", risk_level=RiskLevel.MEDIUM,
        evidence_completeness=1.0,
    )

    with pytest.raises(ValueError, match="fake-id"):
        validate_evidence_chain({source.source_id: source}, brief)


def test_live_workflow_classifies_final_lineage_failure_as_llm_output_error() -> None:
    event, source = _event_and_source()
    invalid_assessments = [
        AgentAssessment(
            agent_name="technical_analyst",
            stance="neutral",
            summary="技术结论",
            claims=["技术结论"],
            claim_evidence=[
                ClaimEvidence(
                    claim_id="technical-1",
                    claim="技术结论",
                    evidence_ids=[source.source_id],
                )
            ],
            evidence_ids=[source.source_id],
            confidence=0.7,
        ),
        AgentAssessment(
            agent_name="bull_researcher",
            stance="support",
            summary="支持结论",
            claims=["支持结论"],
            claim_evidence=[
                ClaimEvidence(
                    claim_id="bull-1",
                    claim="支持结论",
                    evidence_ids=[source.source_id],
                )
            ],
            evidence_ids=[source.source_id],
            confidence=0.7,
        ),
    ]
    invalid_brief = ResearchBrief(
        brief_id="brief-invalid-lineage",
        event=event,
        assessments=invalid_assessments,
        final_summary="测试结论",
        risk_level=RiskLevel.MEDIUM,
        evidence_completeness=1.0,
    )
    workflow = object.__new__(LiveResearchWorkflow)
    workflow.graph = SimpleNamespace(invoke=lambda _state: {"brief": invalid_brief})

    with pytest.raises(LLMOutputError, match="structured evidence contract"):
        workflow.invoke(event, [source])


def test_llm_requires_both_explicit_enablement_and_key() -> None:
    assert Settings(llm_enabled=False, llm_api_key="configured").can_use_llm is False
    assert Settings(llm_enabled=True, llm_api_key=None).can_use_llm is False
    assert Settings(llm_enabled=True, llm_api_key="configured").can_use_llm is True
