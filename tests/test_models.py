from datetime import datetime

import pytest
from pydantic import ValidationError

from finscope.models import (
    AgentAssessment,
    ClaimEvidence,
    EventType,
    ResearchBrief,
    RiskLevel,
    StockEvent,
)


def make_event() -> StockEvent:
    return StockEvent(
        event_id="evt-demo-001",
        ts_code="000001.SZ",
        name="平安银行",
        event_type=EventType.VOLUME_ANOMALY,
        occurred_at=datetime(2026, 7, 18, 15, 0),
        trigger_reason="成交量达到近20日均量的2.3倍",
        trigger_value=2.3,
        source_ids=["market-001"],
    )


def test_stock_event_rejects_invalid_ts_code() -> None:
    with pytest.raises(ValidationError):
        make_event().model_copy(update={"ts_code": "AAPL"}).model_validate(
            {**make_event().model_dump(), "ts_code": "AAPL"}
        )


def test_brief_requires_evidence_for_positive_coverage() -> None:
    assessment = AgentAssessment(
        agent_name="audit",
        stance="audit",
        summary="存在一条待核查结论",
        claims=["成交量明显放大"],
        evidence_ids=[],
        confidence=0.6,
    )
    with pytest.raises(ValidationError):
        ResearchBrief(
            brief_id="brief-001",
            event=make_event(),
            assessments=[assessment],
            final_summary="需要进一步核查",
            risk_level=RiskLevel.MEDIUM,
            evidence_completeness=0.5,
        )


def test_claim_evidence_must_refer_to_a_declared_legacy_claim() -> None:
    with pytest.raises(ValidationError, match="absent from claims"):
        AgentAssessment(
            agent_name="event_analysis",
            stance="neutral",
            summary="事件分析完成",
            claims=["已触发规则"],
            claim_evidence=[ClaimEvidence(claim="未声明的主张", evidence_ids=["market-001"])],
            confidence=0.8,
        )
