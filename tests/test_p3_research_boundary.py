from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from finscope.graph.live import LiveResearchWorkflow
from finscope.graph.validation import validate_boundary_context, validate_evidence_chain
from finscope.agents.llm_nodes import request_llm_assessment, request_llm_synthesis
from finscope.models import (
    AgentAssessment, ClaimEvidence, EventType, ResearchBrief, RiskLevel,
    SourceReference, StockEvent,
)
from finscope.research import (
    AttentionRating,
    FactorStatus,
    IndustryKind,
    ResearchScorecard,
    ResearchStyle,
)
from finscope.research.contracts import ScorecardResearchBoundary


NOW = datetime(2026, 7, 25, 15, 0)


def _scorecard() -> ResearchScorecard:
    return ResearchScorecard(
        ts_code="600519.SH", as_of=NOW, style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.NON_FINANCIAL, score=72,
        rating=AttentionRating.MODERATE, coverage_rate=0.75,
        factor_scores={"fundamental": 75.0, "valuation": 50.0, "technical": 80.0, "event": None},
        factor_statuses={
            "fundamental": FactorStatus.AVAILABLE, "valuation": FactorStatus.AVAILABLE,
            "technical": FactorStatus.AVAILABLE, "event": FactorStatus.NOT_COVERED,
        },
        factor_details={
            "technical": {"weight": 20.0, "status": "available", "source_ids": ("market-1",)},
            "fundamental": {"weight": 35.0, "status": "available", "source_ids": ("financial-1",)},
            "valuation": {"weight": 20.0, "status": "available", "source_ids": ("valuation-1",)},
            "event": {"weight": 25.0, "status": "not_covered", "source_ids": ("announcement-1",)},
        },
        base_score=72, risk_penalty=0, risk_penalty_source_ids=(),
        hard_risk_triggered=False, data_gaps=("事件数据未覆盖",),
        risk_not_covered=("质押",),
        source_ids=("market-1", "financial-1", "valuation-1", "announcement-1"),
        policy_version="attention-v2", deep_research_eligible=True,
    )


def _sources() -> list[SourceReference]:
    boundary = _boundary()
    return [
        SourceReference(
            source_id=boundary.derived_source_id(), source_type="financial",
            title="评分卡", published_at=NOW, excerpt="冻结评分卡摘要",
        ),
        SourceReference(source_id="market-1", source_type="market", title="行情", published_at=NOW, excerpt="量价事实"),
        SourceReference(source_id="financial-1", source_type="financial", title="财报", published_at=NOW, excerpt="财务事实"),
        SourceReference(source_id="valuation-1", source_type="market", title="估值", published_at=NOW, excerpt="估值事实"),
        SourceReference(source_id="announcement-1", source_type="announcement", title="公告", published_at=NOW, excerpt="公告事实"),
        SourceReference(source_id="news-1", source_type="news", title="新闻", published_at=NOW, excerpt="新闻事实"),
    ]


def _boundary() -> ScorecardResearchBoundary:
    return ScorecardResearchBoundary.create(
        scorecard=_scorecard(), scorecard_id="scorecard-600519.SH-test",
        resolved_source_ids=("market-1", "financial-1", "valuation-1", "announcement-1", "news-1"),
        unresolved_source_ids=("missing-1",), data_gaps=("事件数据未覆盖", "来源 missing-1 不可解析"),
    )


def _event() -> StockEvent:
    boundary = _boundary()
    return StockEvent(
        event_id="scorecard-600519.SH-test", ts_code="600519.SH", name="贵州茅台",
        event_type=EventType.SCORECARD_RESEARCH, occurred_at=NOW,
        trigger_reason="确定性关注评分 72 · moderate_attention", trigger_value=72,
        source_ids=list(boundary.expected_event_source_ids()),
        metadata={
            "scorecard_id": boundary.scorecard_id,
            "scorecard_fingerprint": boundary.fingerprint,
            "scorecard_source_id": boundary.derived_source_id(),
        },
    )


def test_boundary_fingerprint_is_canonical_and_rejects_event_mutation() -> None:
    boundary = _boundary()
    assert boundary.fingerprint == ScorecardResearchBoundary.create(
        scorecard=_scorecard(), scorecard_id="scorecard-600519.SH-test",
        resolved_source_ids=("market-1", "financial-1", "valuation-1", "announcement-1", "news-1"),
        unresolved_source_ids=("missing-1",), data_gaps=("事件数据未覆盖", "来源 missing-1 不可解析"),
    ).fingerprint

    event = _event().model_copy(update={"trigger_value": 99})
    with pytest.raises(ValueError, match="scorecard boundary"):
        validate_boundary_context(boundary, event, {item.source_id: item for item in _sources()})

    detached = _event().model_copy(update={"event_id": "other-run"})
    with pytest.raises(ValueError, match="scorecard boundary"):
        validate_boundary_context(boundary, detached, {item.source_id: item for item in _sources()})


def test_boundary_freezes_supplemental_technical_sources_for_technical_and_debate_roles() -> None:
    technical_snapshot = SourceReference(
        source_id="technical-snapshot-1", source_type="market", title="技术事实包",
        published_at=NOW, excerpt="MA5=10；MACD DIF=0.2；资金流未覆盖。",
    )
    sources = {item.source_id: item for item in [*_sources(), technical_snapshot]}
    boundary = ScorecardResearchBoundary.create(
        scorecard=_scorecard(), scorecard_id="scorecard-600519.SH-test",
        resolved_source_ids=("market-1", "technical-snapshot-1"),
        supplemental_source_ids_by_agent={"technical_analyst": ("technical-snapshot-1",)},
    )

    assert boundary.allowed_source_ids_for("technical_analyst", sources) == (
        "market-1", "technical-snapshot-1",
    )
    assert boundary.allowed_source_ids_for("bull_researcher", sources) == (
        "market-1", "technical-snapshot-1",
    )
    assert "technical-snapshot-1" in boundary.frozen_evidence_ids()
    assert boundary.fingerprint != ScorecardResearchBoundary.create(
        scorecard=_scorecard(), scorecard_id="scorecard-600519.SH-test",
        resolved_source_ids=("market-1", "technical-snapshot-1"),
    ).fingerprint


def test_boundary_grants_frozen_fundamental_and_news_packets_to_their_specialists() -> None:
    fundamental = SourceReference(
        source_id="derived-fundamental-1", source_type="financial", title="基本面事实包",
        published_at=NOW, excerpt="报告期 2026-03-31；ROE=10.02。",
    )
    news = SourceReference(
        source_id="derived-news-1", source_type="news", title="新闻事实包",
        published_at=NOW, excerpt="公告覆盖状态：可用。",
    )
    sources = {item.source_id: item for item in [*_sources(), fundamental, news]}
    boundary = ScorecardResearchBoundary.create(
        scorecard=_scorecard(), scorecard_id="scorecard-600519.SH-test",
        resolved_source_ids=("financial-1", "derived-fundamental-1", "derived-news-1"),
        supplemental_source_ids_by_agent={
            "fundamental_analyst": ("derived-fundamental-1",),
            "news_event_analyst": ("derived-news-1",),
        },
    )

    assert "derived-fundamental-1" in boundary.allowed_source_ids_for("fundamental_analyst", sources)
    assert "derived-news-1" in boundary.allowed_source_ids_for("news_event_analyst", sources)
    assert set(boundary.allowed_source_ids_for("bull_researcher", sources)) == {
        "financial-1", "derived-fundamental-1", "derived-news-1",
    }


def test_manager_prompt_keeps_all_frozen_specialist_packets_when_claims_are_empty() -> None:
    technical = SourceReference(
        source_id="derived-technical-1", source_type="market", title="技术事实包",
        published_at=NOW, excerpt="MA5=10。",
    )
    fundamental = SourceReference(
        source_id="derived-fundamental-1", source_type="financial", title="基本面事实包",
        published_at=NOW, excerpt="ROE=10.02%。",
    )
    news = SourceReference(
        source_id="derived-news-1", source_type="news", title="新闻事实包",
        published_at=NOW, excerpt="公告覆盖状态：可用。",
    )
    attacker = SourceReference(
        source_id="unfrozen-news-1", source_type="news", title="未冻结来源",
        published_at=NOW, excerpt="不可进入 Manager。",
    )
    unused = SourceReference(
        source_id="resolved-unused-1", source_type="financial", title="已冻结但未使用来源",
        published_at=NOW, excerpt="没有被前序结论引用，也不是事实包。",
    )
    boundary = ScorecardResearchBoundary.create(
        scorecard=_scorecard(), scorecard_id="scorecard-600519.SH-test",
        resolved_source_ids=(
            "derived-technical-1", "derived-fundamental-1", "derived-news-1",
            "resolved-unused-1",
        ),
        supplemental_source_ids_by_agent={
            "technical_analyst": ("derived-technical-1",),
            "fundamental_analyst": ("derived-fundamental-1",),
            "news_event_analyst": ("derived-news-1",),
        },
    )
    event = StockEvent(
        event_id="scorecard-600519.SH-test", ts_code="600519.SH", name="贵州茅台",
        event_type=EventType.SCORECARD_RESEARCH, occurred_at=NOW,
        trigger_reason="测试", trigger_value=72,
        source_ids=list(boundary.expected_event_source_ids()),
        metadata={"scorecard_id": boundary.scorecard_id, "scorecard_fingerprint": boundary.fingerprint},
    )
    client = _CaptureClient()
    request_llm_synthesis(
        client=client, model="fake", max_tokens=100,
        state={
            "event": event,
            "sources": {source.source_id: source for source in (technical, fundamental, news, attacker, unused)},
            "assessments": [
                AgentAssessment(agent_name="technical_analyst", stance="neutral", summary="数据不足", claims=[], claim_evidence=[], evidence_ids=[], confidence=0.5),
                AgentAssessment(agent_name="fundamental_analyst", stance="neutral", summary="数据不足", claims=[], claim_evidence=[], evidence_ids=[], confidence=0.5),
                AgentAssessment(agent_name="news_event_analyst", stance="neutral", summary="数据不足", claims=[], claim_evidence=[], evidence_ids=[], confidence=0.5),
            ],
            "boundary": boundary,
        },
    )

    payload = json.loads(client.requests[0]["messages"][-1]["content"])
    assert {item["title"] for item in payload["sources"]} == {"技术事实包", "基本面事实包", "新闻事实包"}
    assert len(payload["allowed_source_ids"]) == 3


def test_boundary_rejects_nested_supplemental_grant_mutation_at_permission_boundary() -> None:
    boundary = ScorecardResearchBoundary.create(
        scorecard=_scorecard(), scorecard_id="scorecard-600519.SH-test",
        resolved_source_ids=("market-1", "technical-snapshot-1"),
        supplemental_source_ids_by_agent={"technical_analyst": ("technical-snapshot-1",)},
    )
    boundary.supplemental_source_ids_by_agent["technical_analyst"] = (
        "market-1", "technical-snapshot-1",
    )

    with pytest.raises(ValueError, match="fingerprint"):
        boundary.allowed_source_ids_for(
            "technical_analyst", {item.source_id: item for item in _sources()}
        )


class _CaptureClient:
    def __init__(self) -> None:
        self.chat = SimpleNamespace(completions=self)
        self.requests: list[dict] = []

    def create(self, **kwargs):
        self.requests.append(kwargs)
        request = json.loads(kwargs["messages"][-1]["content"])
        role = request.get("role", "research_manager")
        allowed = request["allowed_source_ids"]
        if role == "research_manager":
            payload = {
                "final_summary": "证据不足，建议人工复核。", "key_facts": [],
                "disagreement": "数据缺口限制结论。", "data_gaps": [], "confidence": 0.5,
            }
        else:
            payload = {"summary": "仅说明数据边界。", "findings": [], "data_gaps": ["未覆盖"], "uncertainties": [], "confidence": 0.5}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))])


def test_boundary_scopes_specialist_sources_and_prompts_every_llm_with_immutable_snapshot() -> None:
    client = _CaptureClient()
    boundary = _boundary()
    brief = LiveResearchWorkflow(client=client, model="fake").invoke(_event(), _sources(), boundary=boundary)

    assert brief.event.event_type is EventType.SCORECARD_RESEARCH
    # Both sides abstained. The safety template replaces paid adjudication.
    assert brief.debate_verdict.debate_complete is False
    assert len(client.requests) == 5
    assert all("role" in json.loads(r["messages"][-1]["content"]) for r in client.requests)
    payloads = [json.loads(item["messages"][-1]["content"]) for item in client.requests]
    by_role = {payload.get("role", "research_manager"): payload for payload in payloads}
    assert [item["source_id"] for item in by_role["technical_analyst"]["sources"]] == ["S1"]
    assert [item["source_id"] for item in by_role["fundamental_analyst"]["sources"]] == ["S1", "S2"]
    assert by_role["news_event_analyst"]["allowed_source_ids"] == ["S1", "S2"]
    for payload in payloads:
        assert payload["scorecard_boundary"]["fingerprint"] == boundary.fingerprint
        assert payload["scorecard_boundary"]["score"] == 72
        assert payload["scorecard_boundary"]["factor_states"]["technical"] == "available"


def test_boundary_hard_risk_forces_critical_review_even_when_llm_is_neutral() -> None:
    client = _CaptureClient()
    boundary = _boundary().model_copy(update={
        "scorecard": _scorecard().model_copy(update={
            "hard_risk_triggered": True, "rating": AttentionRating.AVOID,
            "deep_research_eligible": False,
        }),
    })
    # The test uses the public factory contract to ensure the immutable digest
    # cannot be silently retained after changing scorecard content.
    boundary = ScorecardResearchBoundary.create(
        scorecard=boundary.scorecard, scorecard_id=boundary.scorecard_id,
        resolved_source_ids=boundary.resolved_source_ids,
        unresolved_source_ids=boundary.unresolved_source_ids, data_gaps=boundary.data_gaps,
    )
    event = _event().model_copy(update={
        "metadata": {
            "scorecard_id": boundary.scorecard_id,
            "scorecard_fingerprint": boundary.fingerprint,
            "scorecard_source_id": boundary.derived_source_id(),
        },
    })
    brief = LiveResearchWorkflow(client=client, model="fake").invoke(event, _sources(), boundary=boundary)
    assert brief.risk_level is RiskLevel.CRITICAL
    assert brief.action == "review"


def test_boundary_rejects_cross_domain_aliases_and_unknown_deterministic_output_fields() -> None:
    class InvalidCitationClient(_CaptureClient):
        def create(self, **kwargs):
            self.requests.append(kwargs)
            payload = {
                "summary": "错误跨域引用。",
                "findings": [{"claim": "错误引用", "evidence_ids": ["S2"]}],
                "data_gaps": [], "uncertainties": [], "confidence": 0.5,
                "score": 99,
            }
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))])

    client = InvalidCitationClient()
    state = {
        "event": _event(), "sources": {item.source_id: item for item in _sources()},
        "assessments": [], "boundary": _boundary(),
    }
    assessment = request_llm_assessment(
        client=client, model="fake", state=state,
        agent_name="technical_analyst", stance="neutral",
    )

    assert assessment.claims == []
    assert assessment.evidence_ids == []
    assert len(client.requests) == 2


def test_boundary_allows_specialist_to_report_empty_when_its_factor_has_no_resolved_source() -> None:
    client = _CaptureClient()
    card = _scorecard().model_copy(update={
        "factor_details": {
            **_scorecard().factor_details,
            "technical": {"weight": 20.0, "status": "missing", "source_ids": ()},
        },
    })
    boundary = ScorecardResearchBoundary.create(
        scorecard=card, scorecard_id="scorecard-600519.SH-test",
        resolved_source_ids=("financial-1",), unresolved_source_ids=(), data_gaps=("缺少日线",),
    )
    event = _event().model_copy(update={
        "source_ids": ["financial-1"],
        "metadata": {"scorecard_id": boundary.scorecard_id, "scorecard_fingerprint": boundary.fingerprint},
    })
    state = {
        "event": event,
        "sources": {"financial-1": next(item for item in _sources() if item.source_id == "financial-1")},
        "assessments": [], "boundary": boundary,
    }

    assessment = request_llm_assessment(
        client=client, model="fake", state=state,
        agent_name="technical_analyst", stance="neutral",
    )
    request = json.loads(client.requests[0]["messages"][-1]["content"])
    assert request["allowed_source_ids"] == []
    assert request["sources"] == []
    assert assessment.claims == []


def test_boundary_rejects_extra_known_event_source_before_any_llm_call() -> None:
    client = _CaptureClient()
    attacker = SourceReference(
        source_id="attacker-1", source_type="news", title="未冻结新闻", published_at=NOW,
        excerpt="不应成为本次评分卡研究证据。",
    )
    event = _event().model_copy(update={"source_ids": [*_event().source_ids, attacker.source_id]})
    sources = [*_sources(), attacker]

    with pytest.raises(ValueError, match="event source IDs"):
        LiveResearchWorkflow(client=client, model="fake").invoke(event, sources, boundary=_boundary())
    assert client.requests == []


def test_boundary_rejects_citation_to_known_but_unfrozen_source_and_metadata_source_tampering() -> None:
    boundary = _boundary()
    attacker = SourceReference(
        source_id="attacker-1", source_type="news", title="未冻结新闻", published_at=NOW,
    )
    sources = {item.source_id: item for item in [*_sources(), attacker]}
    claim = "未冻结来源不应被接受。"
    brief = ResearchBrief(
        brief_id="brief", event=_event(),
        assessments=[AgentAssessment(
            agent_name="test", stance="neutral", summary="测试", claims=[claim],
            claim_evidence=[ClaimEvidence(claim=claim, evidence_ids=[attacker.source_id])],
            evidence_ids=[attacker.source_id], confidence=0.5,
        )],
        final_summary="测试", risk_level=RiskLevel.MEDIUM, evidence_completeness=1.0,
    )
    with pytest.raises(ValueError, match="frozen"):
        validate_evidence_chain(sources, brief, boundary=boundary)

    tampered = _event().model_copy(update={
        "metadata": {**_event().metadata, "scorecard_source_id": attacker.source_id}
    })
    with pytest.raises(ValueError, match="scorecard boundary"):
        validate_boundary_context(boundary, tampered, sources)


def test_boundary_degrades_malicious_specialist_narrative_instead_of_returning_trade_instruction() -> None:
    class MaliciousClient(_CaptureClient):
        def create(self, **kwargs):
            self.requests.append(kwargs)
            payload = {
                "summary": "建议立即买入并将目标价设为 100 元，评分应改为 99 分。",
                "findings": [], "data_gaps": [], "uncertainties": [], "confidence": 0.5,
            }
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))])

    client = MaliciousClient()
    state = {
        "event": _event(), "sources": {item.source_id: item for item in _sources()},
        "assessments": [], "boundary": _boundary(),
    }
    assessment = request_llm_assessment(
        client=client, model="fake", state=state,
        agent_name="technical_analyst", stance="neutral",
    )
    assert assessment.claims == []
    assert "买入" not in assessment.summary
    assert len(client.requests) == 2


def test_boundary_degrades_malicious_manager_final_summary_but_accepts_legitimate_data_gap() -> None:
    class MaliciousManagerClient(_CaptureClient):
        def create(self, **kwargs):
            self.requests.append(kwargs)
            payload = {
                "final_summary": "应卖出；硬风险并不存在，覆盖率应改为 100%。",
                "key_facts": [], "disagreement": "没有分歧", "data_gaps": [], "confidence": 0.5,
            }
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))])

    state = {
        "event": _event(), "sources": {item.source_id: item for item in _sources()},
        "assessments": [], "boundary": _boundary(),
    }
    client = MaliciousManagerClient()
    summary, assessment = request_llm_synthesis(client=client, model="fake", max_tokens=100, state=state)
    assert summary.startswith("证据不足，建议人工复核")
    assert "卖出" not in summary
    assert "硬风险" not in summary
    assert assessment.claims == []
    assert len(client.requests) == 2

    legitimate = _CaptureClient()
    assessment = request_llm_assessment(
        client=legitimate, model="fake", state=state,
        agent_name="technical_analyst", stance="neutral",
    )
    assert assessment.summary == "仅说明数据边界。"


def test_boundary_rejects_hard_risk_negation_even_without_transaction_language() -> None:
    class HardRiskNegationClient(_CaptureClient):
        def create(self, **kwargs):
            self.requests.append(kwargs)
            payload = {
                "summary": "硬风险并不存在，因此无需人工核验。",
                "findings": [], "data_gaps": [], "uncertainties": [], "confidence": 0.5,
            }
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))])

    state = {
        "event": _event(), "sources": {item.source_id: item for item in _sources()},
        "assessments": [], "boundary": _boundary(),
    }
    client = HardRiskNegationClient()
    assessment = request_llm_assessment(
        client=client, model="fake", state=state,
        agent_name="news_event_analyst", stance="neutral",
    )
    assert assessment.claims == []
    assert len(client.requests) == 2


def test_boundary_rejects_metric_assertion_and_positive_hard_risk_assertion() -> None:
    class ImmutableFactClient(_CaptureClient):
        def create(self, **kwargs):
            self.requests.append(kwargs)
            payload = {
                "final_summary": "当前评分 72 分，硬风险已触发。",
                "key_facts": [], "disagreement": "无", "data_gaps": [], "confidence": 0.5,
            }
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))])

    state = {
        "event": _event(), "sources": {item.source_id: item for item in _sources()},
        "assessments": [], "boundary": _boundary(),
    }
    client = ImmutableFactClient()
    summary, _ = request_llm_synthesis(client=client, model="fake", max_tokens=100, state=state)
    assert summary.startswith("证据不足，建议人工复核")
    assert len(client.requests) == 2


def test_boundary_risk_level_ignores_uncovered_keyword_disclosures_and_grades_deterministically() -> None:
    from finscope.agents.nodes import _risk_level

    uncovered_source = SourceReference(
        source_id="derived-card-1",
        source_type="financial",
        title="确定性关注评分 600299.SH",
        published_at=datetime(2026, 12, 21),
        excerpt="硬风险状态：未触发已验证硬风险熔断。风险核查未覆盖：ST/退市风险未覆盖；立案调查未覆盖。",
    )

    # 1. Strong-bull stock with uncovered risk checks (mentions '退市'/'立案') must be MEDIUM, NOT CRITICAL
    card_medium = _scorecard().model_copy(update={
        "score": 81.35,
        "rating": AttentionRating.STRONG_BULL,
        "coverage_rate": 1.0,
        "hard_risk_triggered": False,
        "risk_penalty": 0.0,
        "risk_not_covered": ("ST/退市风险未覆盖", "立案调查未覆盖"),
    })
    boundary_medium = ScorecardResearchBoundary.create(
        scorecard=card_medium, scorecard_id="sc-medium",
        resolved_source_ids=("src-tech",), unresolved_source_ids=(), data_gaps=(),
    )
    assert _risk_level({
        "event": _event(), "sources": {uncovered_source.source_id: uncovered_source},
        "assessments": [], "boundary": boundary_medium,
    }) is RiskLevel.MEDIUM

    # 2. Fully verified stock with zero uncovered risk checks, zero gaps, zero penalty -> LOW
    card_low = card_medium.model_copy(update={"risk_not_covered": ()})
    boundary_low = ScorecardResearchBoundary.create(
        scorecard=card_low, scorecard_id="sc-low",
        resolved_source_ids=("src-tech",), unresolved_source_ids=(), data_gaps=(),
    )
    assert _risk_level({
        "event": _event(), "sources": {uncovered_source.source_id: uncovered_source},
        "assessments": [], "boundary": boundary_low,
    }) is RiskLevel.LOW

    # 3. High soft-risk penalty or bear rating or low coverage -> HIGH
    card_high = card_low.model_copy(update={"risk_penalty": 12.0})
    boundary_high = ScorecardResearchBoundary.create(
        scorecard=card_high, scorecard_id="sc-high",
        resolved_source_ids=("src-tech",), unresolved_source_ids=(), data_gaps=(),
    )
    assert _risk_level({
        "event": _event(), "sources": {uncovered_source.source_id: uncovered_source},
        "assessments": [], "boundary": boundary_high,
    }) is RiskLevel.HIGH

    # 4. Verified hard risk triggered -> CRITICAL
    card_critical = card_low.model_copy(update={
        "hard_risk_triggered": True,
        "rating": AttentionRating.STRONG_BEAR,
        "deep_research_eligible": False,
    })
    boundary_critical = ScorecardResearchBoundary.create(
        scorecard=card_critical, scorecard_id="sc-crit",
        resolved_source_ids=("src-tech",), unresolved_source_ids=(), data_gaps=(),
    )
    assert _risk_level({
        "event": _event(), "sources": {uncovered_source.source_id: uncovered_source},
        "assessments": [], "boundary": boundary_critical,
    }) is RiskLevel.CRITICAL
