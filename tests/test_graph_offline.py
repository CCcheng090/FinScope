from datetime import datetime

import pytest

from finscope.graph import run_offline_workflow
from finscope.models import EventType, ResearchBrief, RiskLevel, SourceReference, StockEvent


def _source() -> SourceReference:
    return SourceReference(
        source_id="announcement-001",
        source_type="announcement",
        title="股东减持计划公告",
        published_at=datetime(2026, 7, 20, 9, 0),
        url="https://example.com/announcements/001",
        excerpt="股东计划减持不超过公司总股本2.1%。",
    )


def _event() -> StockEvent:
    return StockEvent(
        event_id="evt-001",
        ts_code="000001.SZ",
        name="示例公司",
        event_type=EventType.ANNOUNCEMENT,
        occurred_at=datetime(2026, 7, 20, 9, 0),
        trigger_reason="检测到股东减持公告",
        source_ids=["announcement-001"],
    )


def test_offline_workflow_produces_traceable_research_brief():
    brief = run_offline_workflow(_event(), [_source()])

    assert isinstance(brief, ResearchBrief)
    assert brief.brief_id == "brief-evt-001"
    assert brief.risk_level == RiskLevel.HIGH
    assert brief.action == "review"
    assert brief.evidence_completeness == 1.0
    assert [item.agent_name for item in brief.assessments] == [
        "event_analysis",
        "supporting_case",
        "risk_challenge",
        "evidence_audit",
    ]
    assert {
        evidence_id
        for item in brief.assessments
        for evidence_id in item.evidence_ids
    } == {"announcement-001"}
    assert all(
        item.claim_evidence and item.claim_evidence[0].claim == item.claims[0]
        for item in brief.assessments
    )


def test_workflow_rejects_missing_event_source():
    with pytest.raises(ValueError, match="unknown source ids"):
        run_offline_workflow(_event(), [])
