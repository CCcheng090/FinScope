from datetime import datetime

from finscope.agents import evidence_audit_node, event_analysis_node
from finscope.models import AgentAssessment, ClaimEvidence, EventType, SourceReference, StockEvent


def _fixture_state():
    source = SourceReference(
        source_id="announcement-001",
        source_type="announcement",
        title="股东减持计划公告",
        published_at=datetime(2026, 7, 20, 9, 0),
        excerpt="股东计划减持不超过公司总股本2.1%。",
    )
    event = StockEvent(
        event_id="evt-001",
        ts_code="000001.SZ",
        name="示例公司",
        event_type=EventType.ANNOUNCEMENT,
        occurred_at=datetime(2026, 7, 20, 9, 0),
        trigger_reason="检测到股东减持公告",
        source_ids=[source.source_id],
    )
    return {
        "event": event,
        "sources": {source.source_id: source},
        "assessments": [],
    }


def test_agent_node_returns_langgraph_style_partial_update():
    update = event_analysis_node(_fixture_state())

    assert set(update) == {"assessments"}
    assert update["assessments"][0].agent_name == "event_analysis"
    assert update["assessments"][0].evidence_ids == ["announcement-001"]
    assert update["assessments"][0].claim_evidence[0].claim == update["assessments"][0].claims[0]
    assert update["assessments"][0].claim_evidence[0].evidence_ids == ["announcement-001"]


def test_evidence_audit_measures_each_claim_and_reports_unsupported_claim() -> None:
    state = _fixture_state()
    assessment = AgentAssessment(
        agent_name="mixed_claims",
        stance="neutral",
        summary="一条事实有来源，另一条尚待来源支持。",
        claims=["公告披露了减持计划", "该计划必然导致股价下跌"],
        claim_evidence=[
            ClaimEvidence(claim="公告披露了减持计划", evidence_ids=["announcement-001"]),
            ClaimEvidence(claim="该计划必然导致股价下跌", evidence_ids=[]),
        ],
        # Retained only for compatibility; the audit must use claim_evidence.
        evidence_ids=["announcement-001"],
        confidence=0.5,
    )
    state["assessments"] = [assessment]

    update = evidence_audit_node(state)

    assert update["evidence_completeness"] == 0.5
    audit = update["assessments"][0]
    assert "1条无来源主张" in audit.summary
    assert any("无来源主张：mixed_claims：该计划必然导致股价下跌" == item for item in audit.uncertainties)
