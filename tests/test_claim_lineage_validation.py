from datetime import datetime

import pytest

from finscope.agents.nodes import evidence_audit_node
from finscope.graph.validation import validate_evidence_chain
from finscope.models import (
    AgentAssessment,
    ClaimEvidence,
    EventType,
    ResearchBrief,
    RiskLevel,
    SourceReference,
    StockEvent,
)


def _event_and_sources() -> tuple[StockEvent, dict[str, SourceReference]]:
    source = SourceReference(
        source_id="source-1",
        source_type="announcement",
        title="公告",
        published_at=datetime(2026, 7, 22),
        excerpt="公告披露了待实施事项。",
    )
    event = StockEvent(
        event_id="evt-lineage-validation",
        ts_code="600519.SH",
        name="示例公司",
        event_type=EventType.ANNOUNCEMENT,
        occurred_at=datetime(2026, 7, 22),
        trigger_reason="公告触发",
        source_ids=[source.source_id],
    )
    return event, {source.source_id: source}


def _assessment(
    agent_name: str,
    claim_id: str | None,
    *,
    upstream_claim_ids: list[str] | None = None,
    claim: str | None = None,
) -> AgentAssessment:
    claim = claim or f"{agent_name} 结论"
    return AgentAssessment(
        agent_name=agent_name,
        stance={
            "bull_researcher": "support",
            "bear_researcher": "risk",
        }.get(agent_name, "neutral"),
        summary=claim,
        claims=[claim],
        claim_evidence=[
            ClaimEvidence(
                claim_id=claim_id,
                claim=claim,
                evidence_ids=["source-1"],
                upstream_claim_ids=upstream_claim_ids or [],
            )
        ],
        evidence_ids=["source-1"],
        confidence=0.7,
    )


def _brief(assessments: list[AgentAssessment]) -> tuple[dict[str, SourceReference], ResearchBrief]:
    event, sources = _event_and_sources()
    return sources, ResearchBrief(
        brief_id="brief-lineage-validation",
        event=event,
        assessments=assessments,
        final_summary="测试结论。",
        risk_level=RiskLevel.MEDIUM,
        evidence_completeness=1.0,
    )


def _valid_assessments() -> list[AgentAssessment]:
    return [
        _assessment("technical_analyst", "technical-1"),
        _assessment("bull_researcher", "bull-1", upstream_claim_ids=["technical-1"]),
        _assessment(
            "bear_researcher",
            "bear-1",
            upstream_claim_ids=["technical-1", "bull-1"],
        ),
        _assessment(
            "llm_synthesizer",
            None,
            upstream_claim_ids=["technical-1", "bull-1", "bear-1"],
        ),
    ]


def test_rejects_duplicate_claim_ids_across_agents() -> None:
    assessments = _valid_assessments()
    assessments[0] = _assessment("technical_analyst", "bull-1")
    sources, brief = _brief(assessments)

    with pytest.raises(ValueError, match="duplicate claim id"):
        validate_evidence_chain(sources, brief)


def test_rejects_manager_unknown_upstream_claim_id() -> None:
    assessments = _valid_assessments()
    assessments[3] = _assessment(
        "llm_synthesizer", None, upstream_claim_ids=["unknown-1"]
    )
    sources, brief = _brief(assessments)

    with pytest.raises(ValueError, match="unknown upstream claim id"):
        validate_evidence_chain(sources, brief)


def test_rejects_an_identified_manager_claim_without_an_upstream_claim() -> None:
    assessments = _valid_assessments()
    assessments[3] = _assessment("llm_synthesizer", None, upstream_claim_ids=[])
    sources, brief = _brief(assessments)

    with pytest.raises(ValueError, match="Manager finding must cite an upstream claim"):
        validate_evidence_chain(sources, brief)


def test_audit_excludes_identified_manager_claim_without_upstream() -> None:
    event, sources = _event_and_sources()
    assessments = [
        _assessment("technical_analyst", "technical-1"),
        _assessment("llm_synthesizer", "manager-1", upstream_claim_ids=[]),
    ]

    update = evidence_audit_node(
        {"event": event, "sources": sources, "assessments": assessments}
    )

    assert update["evidence_completeness"] == 0.5


def test_only_identified_manager_without_upstream_is_not_legacy() -> None:
    manager = _assessment("llm_synthesizer", "manager-1", upstream_claim_ids=[])
    sources, brief = _brief([manager])
    audit_update = evidence_audit_node(
        {"event": brief.event, "sources": sources, "assessments": [manager]}
    )

    with pytest.raises(ValueError, match="Manager finding must cite an upstream claim"):
        validate_evidence_chain(sources, brief)
    assert audit_update["evidence_completeness"] == 0.0


def test_manager_rejects_and_audit_excludes_an_unrelated_upstream_role() -> None:
    assessments = [
        _assessment("technical_analyst", "technical-1"),
        _assessment("event_analysis", "event-1"),
        _assessment(
            "llm_synthesizer", "manager-1", upstream_claim_ids=["event-1"]
        ),
    ]
    sources, brief = _brief(assessments)
    audit_update = evidence_audit_node(
        {"event": brief.event, "sources": sources, "assessments": assessments}
    )

    with pytest.raises(
        ValueError, match="Manager upstream must reference a research chain claim"
    ):
        validate_evidence_chain(sources, brief)
    assert audit_update["evidence_completeness"] == pytest.approx(2 / 3)


def test_only_manager_and_unrelated_identified_claim_are_not_legacy() -> None:
    assessments = [
        _assessment("event_analysis", "event-1"),
        _assessment(
            "llm_synthesizer", "manager-1", upstream_claim_ids=["event-1"]
        ),
    ]
    sources, brief = _brief(assessments)
    audit_update = evidence_audit_node(
        {"event": brief.event, "sources": sources, "assessments": assessments}
    )

    with pytest.raises(
        ValueError, match="Manager upstream must reference a research chain claim"
    ):
        validate_evidence_chain(sources, brief)
    assert audit_update["evidence_completeness"] == 0.5


def test_rejects_bull_finding_without_a_domain_upstream_claim() -> None:
    assessments = _valid_assessments()
    assessments[1] = _assessment("bull_researcher", "bull-1", upstream_claim_ids=[])
    sources, brief = _brief(assessments)

    with pytest.raises(ValueError, match="Bull finding must cite a domain"):
        validate_evidence_chain(sources, brief)


@pytest.mark.parametrize(
    "upstream_claim_ids",
    [["technical-1"], ["bull-1"]],
    ids=["without-bull", "without-domain"],
)
def test_rejects_bear_finding_without_bull_and_domain_lineage(upstream_claim_ids: list[str]) -> None:
    assessments = _valid_assessments()
    assessments[2] = _assessment("bear_researcher", "bear-1", upstream_claim_ids=upstream_claim_ids)
    sources, brief = _brief(assessments)

    with pytest.raises(ValueError, match="Bear finding must cite both Bull and domain"):
        validate_evidence_chain(sources, brief)


def test_rejects_bear_domain_claim_that_is_not_an_ancestor_of_its_bull_claim() -> None:
    assessments = [
        _assessment("technical_analyst", "technical-1"),
        _assessment("fundamental_analyst", "fundamental-1"),
        _assessment("bull_researcher", "bull-1", upstream_claim_ids=["technical-1"]),
        _assessment(
            "bear_researcher",
            "bear-1",
            upstream_claim_ids=["bull-1", "fundamental-1"],
        ),
    ]
    sources, brief = _brief(assessments)
    audit_update = evidence_audit_node(
        {"event": brief.event, "sources": sources, "assessments": assessments}
    )

    with pytest.raises(ValueError, match="Bear domain upstream must be an ancestor"):
        validate_evidence_chain(sources, brief)
    assert audit_update["evidence_completeness"] == 0.75


def test_rejects_bull_when_it_omits_an_upstream_domain_source() -> None:
    event, sources = _event_and_sources()
    second_source = SourceReference(
        source_id="source-2",
        source_type="financial",
        title="财报",
        published_at=datetime(2026, 7, 22),
        excerpt="财报披露了经营数据。",
    )
    sources[second_source.source_id] = second_source
    assessments = [
        _assessment("technical_analyst", "technical-1"),
        AgentAssessment(
            agent_name="fundamental_analyst",
            stance="neutral",
            summary="基本面结论",
            claims=["基本面结论"],
            claim_evidence=[
                ClaimEvidence(
                    claim_id="fundamental-1",
                    claim="基本面结论",
                    evidence_ids=[second_source.source_id],
                )
            ],
            evidence_ids=[second_source.source_id],
            confidence=0.7,
        ),
        _assessment(
            "bull_researcher",
            "bull-1",
            upstream_claim_ids=["technical-1", "fundamental-1"],
        ),
    ]
    brief = ResearchBrief(
        brief_id="brief-bull-evidence",
        event=event,
        assessments=assessments,
        final_summary="测试结论。",
        risk_level=RiskLevel.MEDIUM,
        evidence_completeness=1.0,
    )
    audit_update = evidence_audit_node(
        {"event": event, "sources": sources, "assessments": assessments}
    )

    with pytest.raises(ValueError, match="Bull evidence must include upstream domain evidence"):
        validate_evidence_chain(sources, brief)
    assert audit_update["evidence_completeness"] == pytest.approx(2 / 3)


def test_rejects_claim_lineage_cycle() -> None:
    assessments = _valid_assessments()
    assessments[0] = _assessment("technical_analyst", "technical-1", upstream_claim_ids=["bull-1"])
    sources, brief = _brief(assessments)

    with pytest.raises(ValueError, match="claim lineage contains a cycle"):
        validate_evidence_chain(sources, brief)


def test_accepts_a_complete_global_claim_lineage() -> None:
    sources, brief = _brief(_valid_assessments())

    validate_evidence_chain(sources, brief)


def test_allows_a_pure_legacy_claim_lineage() -> None:
    assessments = [
        _assessment("technical_analyst", None),
        _assessment("bull_researcher", None),
        _assessment("bear_researcher", None),
    ]
    sources, brief = _brief(assessments)

    validate_evidence_chain(sources, brief)


def test_rejects_a_legacy_manager_ghost_upstream_claim() -> None:
    assessments = [
        _assessment("technical_analyst", None),
        _assessment("bull_researcher", None),
        _assessment(
            "llm_synthesizer", None, upstream_claim_ids=["ghost-claim"]
        ),
    ]
    sources, brief = _brief(assessments)

    with pytest.raises(ValueError, match="unknown upstream claim id: ghost-claim"):
        validate_evidence_chain(sources, brief)


def test_rejects_mixed_legacy_and_identified_claim_lineage() -> None:
    assessments = [
        _assessment("technical_analyst", "technical-1"),
        _assessment("bull_researcher", None),
    ]
    sources, brief = _brief(assessments)

    with pytest.raises(ValueError, match="mixed legacy and identified"):
        validate_evidence_chain(sources, brief)


def test_evidence_audit_reports_untrusted_lineage_and_excludes_illegal_bull_claim() -> None:
    event, sources = _event_and_sources()
    assessments = [
        _assessment("technical_analyst", "technical-1"),
        _assessment("bull_researcher", "bull-1", upstream_claim_ids=[]),
    ]

    update = evidence_audit_node(
        {"event": event, "sources": sources, "assessments": assessments}
    )

    audit = update["assessments"][0]
    assert update["evidence_completeness"] == 0.5
    assert "血缘不可信" in audit.summary
    assert any("Bull finding must cite a domain" in item for item in audit.uncertainties)


def test_evidence_audit_excludes_only_invalid_manager_claim() -> None:
    event, sources = _event_and_sources()
    assessments = _valid_assessments()
    assessments[3] = _assessment(
        "llm_synthesizer", None, upstream_claim_ids=["ghost-claim"]
    )

    update = evidence_audit_node(
        {"event": event, "sources": sources, "assessments": assessments}
    )

    audit = update["assessments"][0]
    assert update["evidence_completeness"] == 0.75
    assert any("unknown upstream claim id: ghost-claim" in item for item in audit.uncertainties)
    assert any("llm_synthesizer" in item for item in audit.uncertainties)
    assert not any("未覆盖主张：bull_researcher" in item for item in audit.uncertainties)
    assert not any("未覆盖主张：bear_researcher" in item for item in audit.uncertainties)


def test_legacy_audit_excludes_only_manager_ghost_claim() -> None:
    event, sources = _event_and_sources()
    assessments = [
        _assessment("technical_analyst", None),
        _assessment("bull_researcher", None),
        _assessment("bear_researcher", None),
        _assessment(
            "llm_synthesizer", None, upstream_claim_ids=["ghost-claim"]
        ),
    ]

    update = evidence_audit_node(
        {"event": event, "sources": sources, "assessments": assessments}
    )

    audit = update["assessments"][0]
    assert update["evidence_completeness"] == 0.75
    assert any("未覆盖主张：llm_synthesizer" in item for item in audit.uncertainties)
    assert not any("未覆盖主张：bull_researcher" in item for item in audit.uncertainties)
    assert not any("未覆盖主张：bear_researcher" in item for item in audit.uncertainties)


def test_audit_propagates_incomplete_mapping_to_dependent_bull_claim() -> None:
    event, sources = _event_and_sources()
    technical = AgentAssessment(
        agent_name="technical_analyst",
        stance="neutral",
        summary="技术映射不完整",
        claims=["有映射的技术结论", "缺少映射的技术结论"],
        claim_evidence=[
            ClaimEvidence(
                claim_id="technical-1",
                claim="有映射的技术结论",
                evidence_ids=["source-1"],
            )
        ],
        evidence_ids=["source-1"],
        confidence=0.7,
    )
    bull = _assessment(
        "bull_researcher", "bull-1", upstream_claim_ids=["technical-1"]
    )

    update = evidence_audit_node(
        {"event": event, "sources": sources, "assessments": [technical, bull]}
    )

    audit = update["assessments"][0]
    assert update["evidence_completeness"] == 0.0
    assert any("未覆盖主张：bull_researcher" in item for item in audit.uncertainties)


def test_audit_invalidates_only_the_matching_claim_id_when_claim_text_repeats() -> None:
    event, sources = _event_and_sources()
    repeated = AgentAssessment(
        agent_name="technical_analyst",
        stance="neutral",
        summary="重复结论",
        claims=["重复结论", "重复结论"],
        claim_evidence=[
            ClaimEvidence(
                claim_id="technical-1",
                claim="重复结论",
                evidence_ids=["source-1"],
            ),
            ClaimEvidence(
                claim_id="technical-2",
                claim="重复结论",
                evidence_ids=["source-1"],
                upstream_claim_ids=["ghost-claim"],
            ),
        ],
        evidence_ids=["source-1"],
        confidence=0.7,
    )

    update = evidence_audit_node(
        {"event": event, "sources": sources, "assessments": [repeated]}
    )

    assert update["evidence_completeness"] == 0.5


def test_evidence_audit_does_not_cover_a_claim_with_any_unknown_source() -> None:
    event, sources = _event_and_sources()
    assessment = AgentAssessment(
        agent_name="technical_analyst",
        stance="neutral",
        summary="来源不完整",
        claims=["来源不完整"],
        claim_evidence=[
            ClaimEvidence(
                claim_id="technical-1",
                claim="来源不完整",
                evidence_ids=["source-1", "ghost-source"],
            )
        ],
        evidence_ids=["source-1", "ghost-source"],
        confidence=0.7,
    )

    update = evidence_audit_node(
        {"event": event, "sources": sources, "assessments": [assessment]}
    )

    assert update["evidence_completeness"] == 0.0
