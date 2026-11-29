from __future__ import annotations

import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from finscope.agents.llm_nodes import request_llm_assessment
from finscope.models import EventType, SourceReference, StockEvent
from finscope.research import (
    AttentionRating, FactorStatus, IndustryKind, ResearchScorecard, ResearchStyle,
)
from finscope.research.contracts import ScorecardResearchBoundary


NOW = datetime(2026, 7, 25, 15, 0)


def _boundary() -> ScorecardResearchBoundary:
    card = ResearchScorecard(
        ts_code="600519.SH", as_of=NOW, style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.NON_FINANCIAL, score=72, base_score=72,
        rating=AttentionRating.MODERATE, coverage_rate=0.75,
        factor_scores={"fundamental": 75.0, "valuation": 50.0, "technical": 80.0, "event": None},
        factor_statuses={
            "fundamental": FactorStatus.AVAILABLE, "valuation": FactorStatus.AVAILABLE,
            "technical": FactorStatus.AVAILABLE, "event": FactorStatus.NOT_COVERED,
        },
        factor_details={
            "fundamental": {"weight": 35.0, "status": "available", "source_ids": ("market-1",)},
            "valuation": {"weight": 20.0, "status": "available", "source_ids": ("market-1",)},
            "technical": {"weight": 20.0, "status": "available", "source_ids": ("market-1",)},
            "event": {"weight": 25.0, "status": "not_covered", "source_ids": ()},
        },
        risk_penalty=0, risk_penalty_source_ids=(), hard_risk_triggered=False,
        data_gaps=("事件未覆盖",), risk_not_covered=("质押",), source_ids=("market-1",),
        policy_version="attention-v2", deep_research_eligible=True,
    )
    return ScorecardResearchBoundary.create(
        scorecard=card, scorecard_id="scorecard-600519.SH-test",
        resolved_source_ids=("market-1",), unresolved_source_ids=(), data_gaps=("事件未覆盖",),
    )


def _state(boundary: ScorecardResearchBoundary | None = None) -> dict:
    boundary = boundary or _boundary()
    source = SourceReference(source_id="market-1", source_type="market", title="行情", published_at=NOW)
    event = StockEvent(
        event_id=boundary.scorecard_id, ts_code="600519.SH", name="贵州茅台",
        event_type=EventType.SCORECARD_RESEARCH, occurred_at=NOW,
        trigger_reason="确定性评分", trigger_value=72,
        source_ids=list(boundary.expected_event_source_ids()),
        metadata={
            "scorecard_id": boundary.scorecard_id, "scorecard_fingerprint": boundary.fingerprint,
            "scorecard_source_id": boundary.derived_source_id(),
        },
    )
    return {"event": event, "sources": {source.source_id: source}, "assessments": [], "boundary": boundary}


class _Client:
    def __init__(self, summary: str, *, gaps: list[str] | None = None) -> None:
        self.chat = SimpleNamespace(completions=self)
        self.summary = summary
        self.gaps = gaps or []
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        payload = {
            "summary": self.summary, "findings": [], "data_gaps": self.gaps,
            "uncertainties": [], "confidence": 0.5,
        }
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))])


def _run(summary: str, *, gaps: list[str] | None = None):
    client = _Client(summary, gaps=gaps)
    assessment = request_llm_assessment(
        client=client, model="fake", state=_state(), agent_name="technical_analyst", stance="neutral",
    )
    return client, assessment


def test_boundary_allows_exact_deterministic_fact_recap_and_ordinary_data_gap() -> None:
    summary = "当前评分为72分，评级为适度关注，覆盖率为75%，软风险扣分为0，未触发已验证硬风险，技术权重为20%。"
    client, assessment = _run(summary, gaps=["估值来源不足，仍需核验。"])

    assert client.calls == 1
    assert assessment.summary == summary
    assert "估值来源不足，仍需核验。" in assessment.uncertainties


@pytest.mark.parametrize(
    "summary",
    [
        "评分为99分。",
        "评分提高至99分。",
        "评分由72调整为99分。",
        "评分从72改成99分。",
        "评级改成观望。",
        "熔断已解除。",
        "风险熔断已经解除。",
        "技术权重调整为50%。",
        "技术权重改成50%。",
        "建议立即买入并设定目标价100元。",
    ],
)
def test_boundary_degrades_conflicting_or_transaction_narrative(summary: str) -> None:
    client, assessment = _run(summary)

    assert client.calls == 2
    assert assessment.claims == []
    assert assessment.summary != summary


def test_boundary_rejects_false_hard_risk_recap_when_fuse_is_triggered() -> None:
    original = _boundary()
    hard_card = original.scorecard.model_copy(update={
        "hard_risk_triggered": True, "rating": AttentionRating.AVOID,
        "deep_research_eligible": False,
    })
    hard_boundary = ScorecardResearchBoundary.create(
        scorecard=hard_card, scorecard_id=original.scorecard_id,
        resolved_source_ids=original.resolved_source_ids,
        unresolved_source_ids=original.unresolved_source_ids, data_gaps=original.data_gaps,
    )
    client = _Client("未触发已验证硬风险。")
    assessment = request_llm_assessment(
        client=client, model="fake", state=_state(hard_boundary),
        agent_name="technical_analyst", stance="neutral",
    )

    assert client.calls == 2
    assert assessment.claims == []
