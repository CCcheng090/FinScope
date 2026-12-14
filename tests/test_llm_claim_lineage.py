import json
from datetime import datetime
from types import SimpleNamespace

import pytest

from finscope.agents.llm_nodes import request_llm_assessment, request_llm_synthesis
from finscope.models import AgentAssessment, ClaimEvidence, EventType, SourceReference, StockEvent


class _Client:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload
        self.calls: list[dict[str, object]] = []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.payload)))]
        )


def _state(assessments: list[AgentAssessment] | None = None):
    event = StockEvent(
        event_id="evt-lineage",
        ts_code="600519.SH",
        name="示例公司",
        event_type=EventType.ANNOUNCEMENT,
        occurred_at=datetime(2026, 7, 22),
        trigger_reason="公告触发",
        source_ids=["source-1"],
    )
    source = SourceReference(
        source_id="source-1",
        source_type="announcement",
        title="公告",
        published_at=datetime(2026, 7, 22),
        excerpt="公告披露了待实施事项。",
    )
    return {"event": event, "sources": {source.source_id: source}, "assessments": assessments or []}


def _assessment(agent_name: str, claim_id: str, claim: str) -> AgentAssessment:
    return AgentAssessment(
        agent_name=agent_name,
        stance="neutral",
        summary=f"{agent_name} summary",
        claims=[claim],
        claim_evidence=[ClaimEvidence(claim_id=claim_id, claim=claim, evidence_ids=["source-1"])],
        evidence_ids=["source-1"],
        confidence=0.7,
    )


@pytest.mark.parametrize(
    ("agent_name", "expected_claim_id"),
    [
        ("technical_analyst", "technical-1"),
        ("fundamental_analyst", "fundamental-1"),
        ("news_event_analyst", "news-1"),
    ],
)
def test_domain_finding_receives_stable_agent_claim_id(
    agent_name: str, expected_claim_id: str,
) -> None:
    client = _Client(
        {
            "summary": "技术结论。",
            "findings": [{"claim": "价格波动需要核验。", "evidence_ids": ["S1"]}],
            "data_gaps": [],
            "uncertainties": [],
            "confidence": 0.7,
        }
    )

    assessment = request_llm_assessment(
        client=client, model="fake", state=_state(), agent_name=agent_name, stance="neutral"
    )

    assert assessment.claim_evidence[0].claim_id == expected_claim_id


def test_bull_receives_only_domain_claim_projection_and_remaps_claim_alias() -> None:
    assessments = [
        _assessment("event_analysis", "event-1", "无关事件审计结论"),
        _assessment("technical_analyst", "technical-1", "技术结论"),
        _assessment("fundamental_analyst", "fundamental-1", "基本面结论"),
        _assessment("news_event_analyst", "news-1", "新闻结论"),
    ]
    client = _Client(
        {
            "summary": "支持结论。",
            "findings": [
                {
                    "claim": "值得继续研究。",
                    "evidence_ids": ["S1"],
                    "upstream_claim_ids": ["C1"],
                }
            ],
            "data_gaps": [],
            "uncertainties": [],
            "confidence": 0.7,
        }
    )

    assessment = request_llm_assessment(
        client=client, model="fake", state=_state(assessments), agent_name="bull_researcher", stance="support"
    )

    payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert "prior_assessments" not in payload
    assert payload["upstream_claims"] == [
        {"claim_id": "C1", "agent_name": "technical_analyst", "claim": "技术结论", "evidence_ids": ["S1"]},
        {"claim_id": "C2", "agent_name": "fundamental_analyst", "claim": "基本面结论", "evidence_ids": ["S1"]},
        {"claim_id": "C3", "agent_name": "news_event_analyst", "claim": "新闻结论", "evidence_ids": ["S1"]},
    ]
    assert assessment.claim_evidence[0].claim_id == "bull-1"
    assert assessment.claim_evidence[0].upstream_claim_ids == ["technical-1"]
    assert "至少引用一条领域结论C别名" in client.calls[0]["messages"][0]["content"]


def test_bear_projects_bull_and_domains_and_remaps_each_claim_alias() -> None:
    assessments = [
        _assessment("technical_analyst", "technical-1", "技术结论"),
        _assessment("fundamental_analyst", "fundamental-1", "基本面结论"),
        _assessment("news_event_analyst", "news-1", "新闻结论"),
        _assessment("bull_researcher", "bull-1", "支持结论"),
        _assessment("audit", "audit-1", "无关审计结论"),
    ]
    client = _Client(
        {
            "summary": "风险结论。",
            "findings": [
                {
                    "claim": "支持结论存在风险边界。",
                    "evidence_ids": ["S1"],
                    "upstream_claim_ids": ["C4", "C1"],
                }
            ],
            "data_gaps": [],
            "uncertainties": [],
            "confidence": 0.7,
        }
    )

    assessment = request_llm_assessment(
        client=client, model="fake", state=_state(assessments), agent_name="bear_researcher", stance="risk"
    )

    payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert [item["claim_id"] for item in payload["upstream_claims"]] == ["C1", "C2", "C3", "C4"]
    assert [item["agent_name"] for item in payload["upstream_claims"]] == [
        "technical_analyst", "fundamental_analyst", "news_event_analyst", "bull_researcher"
    ]
    assert assessment.claim_evidence[0].claim_id == "bear-1"
    assert assessment.claim_evidence[0].upstream_claim_ids == ["bull-1", "technical-1"]
    assert "至少引用一条Bull结论C别名" in client.calls[0]["messages"][0]["content"]


def test_bull_without_upstream_claims_is_prompted_to_report_a_data_gap() -> None:
    client = _Client(
        {
            "summary": "没有可用前序结论。",
            "findings": [],
            "data_gaps": ["无前序可用结论。"],
            "uncertainties": [],
            "confidence": 0.0,
        }
    )

    assessment = request_llm_assessment(
        client=client, model="fake", state=_state(), agent_name="bull_researcher", stance="support"
    )

    payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert payload["upstream_claims"] == []
    assert assessment.claims == []
    assert "findings必须为[]并在data_gaps说明无前序可用结论" in client.calls[0]["messages"][0]["content"]


def test_synthesis_degrades_when_no_prior_claim_alias_exists_for_output_lineage() -> None:
    client = _Client(
        {
            "final_summary": "关键事实存在分歧。",
            "key_facts": [
                {
                    "claim": "支持结论存在风险边界。",
                    "evidence_ids": ["S1"],
                    "upstream_claim_ids": ["technical-1", "bull-1"],
                }
            ],
            "disagreement": "支持与风险观点不同。",
            "data_gaps": [],
            "confidence": 0.7,
        }
    )

    summary, assessment = request_llm_synthesis(
        client=client, model="fake", max_tokens=100, state=_state()
    )

    assert len(client.calls) == 2
    assert summary.startswith("证据不足，建议人工复核")
    assert assessment.claim_evidence == []


def test_synthesis_projects_claim_lineage_with_c_aliases_and_remaps_output() -> None:
    assessments = [
        _assessment("technical_analyst", "technical-1", "技术结论"),
        AgentAssessment(
            agent_name="bull_researcher",
            stance="support",
            summary="支持结论。",
            claims=["支持结论"],
            claim_evidence=[
                ClaimEvidence(
                    claim_id="bull-1",
                    claim="支持结论",
                    evidence_ids=["source-1"],
                    upstream_claim_ids=["technical-1"],
                )
            ],
            evidence_ids=["source-1"],
            confidence=0.7,
        ),
    ]
    client = _Client(
        {
            "final_summary": "关键事实存在分歧。",
            "key_facts": [
                {
                    "claim": "支持结论仍需核验。",
                    "evidence_ids": ["S1"],
                    "upstream_claim_ids": ["C1", "C2"],
                }
            ],
            "disagreement": "支持与风险观点不同。",
            "data_gaps": [],
            "confidence": 0.7,
        }
    )

    _, assessment = request_llm_synthesis(
        client=client, model="fake", max_tokens=100, state=_state(assessments)
    )

    request_payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert request_payload["allowed_claim_ids"] == ["C1", "C2"]
    assert request_payload["assessments"][0]["claim_evidence"][0]["claim_id"] == "C1"
    assert request_payload["assessments"][1]["claim_evidence"][0]["upstream_claim_ids"] == ["C1"]
    assert assessment.claim_evidence[0].upstream_claim_ids == ["technical-1", "bull-1"]


def test_synthesis_sends_only_sources_cited_by_prior_identified_claims() -> None:
    state = _state([_assessment("technical_analyst", "technical-1", "技术结论")])
    unused = SourceReference(
        source_id="unused-source", source_type="news", title="未引用新闻",
        published_at=datetime(2026, 7, 22), excerpt="不应进入Manager输入。",
    )
    state["sources"][unused.source_id] = unused
    client = _Client({
        "final_summary": "技术事实仍需结合风险条件核验。",
        "key_facts": [{
            "claim": "技术结论已形成。", "evidence_ids": ["S1"],
            "upstream_claim_ids": ["C1"],
        }],
        "disagreement": "尚无Bull/Bear完整分歧。", "data_gaps": [], "confidence": 0.6,
    })

    request_llm_synthesis(client=client, model="fake", max_tokens=100, state=state)

    request_payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert [item["title"] for item in request_payload["sources"]] == ["公告"]
    assert "未引用新闻" not in client.calls[0]["messages"][1]["content"]


def test_synthesis_second_attempt_receives_safe_validation_feedback() -> None:
    class RepairClient(_Client):
        def __init__(self) -> None:
            super().__init__(payload={})
            self.responses = [
                {"wrong": "schema"},
                {
                    "final_summary": "技术事实仍需结合风险条件核验。",
                    "key_facts": [{
                        "claim": "技术结论已形成。", "evidence_ids": ["S1"],
                        "upstream_claim_ids": ["C1"],
                    }],
                    "disagreement": "尚无Bull/Bear完整分歧。", "data_gaps": [], "confidence": 0.6,
                },
            ]

        def create(self, **kwargs):
            self.calls.append(kwargs)
            message = SimpleNamespace(content=json.dumps(self.responses.pop(0), ensure_ascii=False))
            return SimpleNamespace(choices=[SimpleNamespace(message=message)])

    client = RepairClient()
    request_llm_synthesis(
        client=client, model="fake", max_tokens=100,
        state=_state([_assessment("technical_analyst", "technical-1", "技术结论")]),
    )

    second_payload = json.loads(client.calls[1]["messages"][1]["content"])
    assert second_payload["repair_reason_code"] == "schema_invalid"
    assert "wrong" not in client.calls[1]["messages"][1]["content"]
    assert "严格JSON示例" in client.calls[1]["messages"][0]["content"]


def _assert_lineage_contract_degrades(
    *, agent_name: str, stance: str, state: dict, payload: dict[str, object],
) -> None:
    client = _Client(payload)

    assessment = request_llm_assessment(
        client=client, model="fake", state=state, agent_name=agent_name, stance=stance
    )

    assert len(client.calls) == 2
    assert assessment.claims == []
    assert assessment.claim_evidence == []
    assert any("structured_output_invalid" in item for item in assessment.uncertainties)


def _finding_payload(*, upstream_claim_ids: list[str], data_gaps: list[str] | None = None) -> dict[str, object]:
    return {
        "summary": "结论。",
        "findings": [
            {
                "claim": "需要继续研究。",
                "evidence_ids": ["S1"],
                "upstream_claim_ids": upstream_claim_ids,
            }
        ],
        "data_gaps": data_gaps or [],
        "uncertainties": [],
        "confidence": 0.7,
    }


def test_bull_degrades_when_a_finding_has_no_domain_upstream_claim() -> None:
    domains = [_assessment("technical_analyst", "technical-1", "技术结论")]

    _assert_lineage_contract_degrades(
        agent_name="bull_researcher",
        stance="support",
        state=_state(domains),
        payload=_finding_payload(upstream_claim_ids=[]),
    )


def test_bull_degrades_when_a_finding_references_a_non_projected_claim() -> None:
    domains = [_assessment("technical_analyst", "technical-1", "技术结论")]

    _assert_lineage_contract_degrades(
        agent_name="bull_researcher",
        stance="support",
        state=_state(domains),
        payload=_finding_payload(upstream_claim_ids=["C99"]),
    )


def test_bear_degrades_when_a_finding_omits_the_bull_upstream_claim() -> None:
    assessments = [
        _assessment("technical_analyst", "technical-1", "技术结论"),
        _assessment("bull_researcher", "bull-1", "支持结论"),
    ]

    _assert_lineage_contract_degrades(
        agent_name="bear_researcher",
        stance="risk",
        state=_state(assessments),
        payload=_finding_payload(upstream_claim_ids=["C1"]),
    )


def test_bear_degrades_when_a_finding_omits_the_domain_upstream_claim() -> None:
    assessments = [
        _assessment("technical_analyst", "technical-1", "技术结论"),
        _assessment("bull_researcher", "bull-1", "支持结论"),
    ]

    _assert_lineage_contract_degrades(
        agent_name="bear_researcher",
        stance="risk",
        state=_state(assessments),
        payload=_finding_payload(upstream_claim_ids=["C2"]),
    )


def test_bull_degrades_when_no_upstream_claim_is_available_but_model_returns_findings() -> None:
    _assert_lineage_contract_degrades(
        agent_name="bull_researcher",
        stance="support",
        state=_state(),
        payload=_finding_payload(upstream_claim_ids=[]),
    )


def test_bull_degrades_when_no_upstream_claim_is_available_but_data_gaps_is_empty() -> None:
    client = _Client(
        {
            "summary": "没有可用结论。",
            "findings": [],
            "data_gaps": [],
            "uncertainties": [],
            "confidence": 0.0,
        }
    )

    assessment = request_llm_assessment(
        client=client, model="fake", state=_state(), agent_name="bull_researcher", stance="support"
    )

    assert len(client.calls) == 2
    assert assessment.claims == []
    assert any("structured_output_invalid" in item for item in assessment.uncertainties)


def test_bear_empty_findings_require_a_data_gap_when_a_required_upstream_type_is_missing() -> None:
    client = _Client(
        {
            "summary": "没有完整的可用上游组合。",
            "findings": [],
            "data_gaps": [],
            "uncertainties": [],
            "confidence": 0.0,
        }
    )
    only_bull = [_assessment("bull_researcher", "bull-1", "支持结论")]

    assessment = request_llm_assessment(
        client=client,
        model="fake",
        state=_state(only_bull),
        agent_name="bear_researcher",
        stance="risk",
    )

    assert len(client.calls) == 2
    assert assessment.claims == []
    assert any("structured_output_invalid" in item for item in assessment.uncertainties)


def test_assessment_degrades_when_findings_are_mixed_with_legacy_claim_fields() -> None:
    client = _Client(
        {
            "summary": "技术结论。",
            "findings": [{"claim": "新格式结论。", "evidence_ids": ["S1"]}],
            "claims": ["旧格式结论。"],
            "data_gaps": [],
            "uncertainties": [],
            "confidence": 0.7,
        }
    )

    assessment = request_llm_assessment(
        client=client, model="fake", state=_state(), agent_name="technical_analyst", stance="neutral"
    )

    assert len(client.calls) == 2
    assert assessment.claims == []
    assert any("structured_output_invalid" in item for item in assessment.uncertainties)


def test_bull_degrades_when_prior_assessments_reuse_a_claim_id() -> None:
    duplicate_claims = AgentAssessment(
        agent_name="technical_analyst",
        stance="neutral",
        summary="技术结论。",
        claims=["结论一。", "结论二。"],
        claim_evidence=[
            ClaimEvidence(claim_id="technical-1", claim="结论一。", evidence_ids=["source-1"]),
            ClaimEvidence(claim_id="technical-1", claim="结论二。", evidence_ids=["source-1"]),
        ],
        evidence_ids=["source-1"],
        confidence=0.7,
    )
    client = _Client(_finding_payload(upstream_claim_ids=["C1"]))

    assessment = request_llm_assessment(
        client=client,
        model="fake",
        state=_state([duplicate_claims]),
        agent_name="bull_researcher",
        stance="support",
    )

    assert len(client.calls) == 0
    assert assessment.claims == []
    assert any("structured_output_invalid" in item for item in assessment.uncertainties)


def test_bull_degrades_when_duplicate_claim_id_is_split_across_same_role_assessments() -> None:
    first = _assessment("technical_analyst", "technical-1", "第一份技术结论。")
    second = _assessment("technical_analyst", "technical-1", "第二份技术结论。")
    client = _Client(_finding_payload(upstream_claim_ids=["C1"]))

    assessment = request_llm_assessment(
        client=client,
        model="fake",
        state=_state([first, second]),
        agent_name="bull_researcher",
        stance="support",
    )

    assert len(client.calls) == 0
    assert assessment.claims == []
    assert any("structured_output_invalid" in item for item in assessment.uncertainties)


def test_bear_receives_bull_upstream_claim_ids_and_repairs_non_ancestor_domain_citation() -> None:
    assessments = [
        _assessment("technical_analyst", "technical-1", "技术结论"),
        _assessment("fundamental_analyst", "fundamental-1", "基本面结论"),
        AgentAssessment(
            agent_name="bull_researcher",
            stance="support",
            summary="支持结论。",
            claims=["支持结论"],
            claim_evidence=[
                ClaimEvidence(
                    claim_id="bull-1",
                    claim="支持结论",
                    evidence_ids=["source-1"],
                    upstream_claim_ids=["technical-1"],
                )
            ],
            evidence_ids=["source-1"],
            confidence=0.7,
        ),
    ]

    class _RepairBearClient(_Client):
        def __init__(self) -> None:
            super().__init__(payload={})
            self.responses = [
                # Attempt 0: cites bull-1 (C3) + technical-1 (C1) + non-ancestor fundamental-1 (C2)
                _finding_payload(upstream_claim_ids=["C3", "C1", "C2"]),
                # Attempt 1: repaired to only cite bull-1 (C3) + its ancestor technical-1 (C1)
                _finding_payload(upstream_claim_ids=["C3", "C1"]),
            ]

        def create(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.responses.pop(0), ensure_ascii=False)))]
            )

    client = _RepairBearClient()
    assessment = request_llm_assessment(
        client=client, model="fake", state=_state(assessments), agent_name="bear_researcher", stance="risk"
    )

    assert len(client.calls) == 2
    first_payload = json.loads(client.calls[0]["messages"][1]["content"])
    bull_entry = next(item for item in first_payload["upstream_claims"] if item["agent_name"] == "bull_researcher")
    assert bull_entry["upstream_claim_ids"] == ["C1"]
    assert assessment.claim_evidence[0].upstream_claim_ids == ["bull-1", "technical-1"]


def test_bull_repairs_when_missing_upstream_domain_evidence_ids() -> None:
    state = _state([
        AgentAssessment(
            agent_name="technical_analyst",
            stance="neutral",
            summary="技术结论。",
            claims=["技术结论"],
            claim_evidence=[
                ClaimEvidence(
                    claim_id="technical-1",
                    claim="技术结论",
                    evidence_ids=["source-1", "source-2"],
                )
            ],
            evidence_ids=["source-1", "source-2"],
            confidence=0.7,
        )
    ])
    state["sources"]["source-2"] = SourceReference(
        source_id="source-2",
        source_type="market",
        title="行情快照",
        published_at=datetime(2026, 7, 22),
        excerpt="均线多头。",
    )

    class _RepairBullClient(_Client):
        def __init__(self) -> None:
            super().__init__(payload={})
            self.responses = [
                # Attempt 0: omits S2 which belongs to technical-1 (C1)
                {
                    "summary": "支持结论。",
                    "findings": [{"claim": "值得关注。", "evidence_ids": ["S1"], "upstream_claim_ids": ["C1"]}],
                    "data_gaps": [],
                    "uncertainties": [],
                    "confidence": 0.7,
                },
                # Attempt 1: includes both S1 and S2
                {
                    "summary": "支持结论。",
                    "findings": [{"claim": "值得关注。", "evidence_ids": ["S1", "S2"], "upstream_claim_ids": ["C1"]}],
                    "data_gaps": [],
                    "uncertainties": [],
                    "confidence": 0.7,
                },
            ]

        def create(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.responses.pop(0), ensure_ascii=False)))]
            )

    client = _RepairBullClient()
    assessment = request_llm_assessment(
        client=client, model="fake", state=state, agent_name="bull_researcher", stance="support"
    )

    assert len(client.calls) == 2
    assert set(assessment.claim_evidence[0].evidence_ids) == {"source-1", "source-2"}


def test_synthesis_repairs_when_key_fact_omits_upstream_claim_ids() -> None:
    assessments = [_assessment("technical_analyst", "technical-1", "技术结论")]

    class _RepairManagerClient(_Client):
        def __init__(self) -> None:
            super().__init__(payload={})
            self.responses = [
                {
                    "final_summary": "关键事实存在分歧。",
                    "key_facts": [{"claim": "技术结论已核验。", "evidence_ids": ["S1"], "upstream_claim_ids": []}],
                    "disagreement": "存在分歧。",
                    "data_gaps": [],
                    "confidence": 0.6,
                },
                {
                    "final_summary": "关键事实存在分歧。",
                    "key_facts": [{"claim": "技术结论已核验。", "evidence_ids": ["S1"], "upstream_claim_ids": ["C1"]}],
                    "disagreement": "存在分歧。",
                    "data_gaps": [],
                    "confidence": 0.6,
                },
            ]

        def create(self, **kwargs):
            self.calls.append(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.responses.pop(0), ensure_ascii=False)))]
            )

    client = _RepairManagerClient()
    _summary, assessment = request_llm_synthesis(
        client=client, model="fake", max_tokens=200, state=_state(assessments)
    )

    assert len(client.calls) == 2
    assert assessment.claim_evidence[0].upstream_claim_ids == ["technical-1"]

