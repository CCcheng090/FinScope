"""Tests for Phase 2: Multi-round adversarial LangGraph debate, early convergence, and structured verdicts."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from types import SimpleNamespace

import pytest

from finscope.graph.live import LiveResearchWorkflow
from finscope.graph.validation import claim_lineage_violations, validate_evidence_chain
from finscope.models import (
    AgentAssessment,
    ClaimEvidence,
    DebateIssueVerdict,
    DebateVerdict,
    EventType,
    ResearchBrief,
    RiskLevel,
    SourceReference,
    StockEvent,
)


def _event_and_sources():
    s1 = SourceReference(
        source_id="src-tech",
        source_type="market",
        title="技术面日线与量价包",
        published_at=datetime(2026, 12, 10),
        excerpt="MA5 上穿 MA20，成交量放大至量比 1.6。",
    )
    s2 = SourceReference(
        source_id="src-fin",
        source_type="financial",
        title="三季报财务事实包",
        published_at=datetime(2026, 12, 10),
        excerpt="营收同比增长 18%，但经营现金流净额为负。",
    )
    s3 = SourceReference(
        source_id="src-news",
        source_type="announcement",
        title="股东减持计划公告",
        published_at=datetime(2026, 12, 10),
        excerpt="持股 5% 以上股东拟减持不超过 1% 股份。",
    )
    event = StockEvent(
        event_id="evt-debate-v3",
        ts_code="600519.SH",
        name="示例科技",
        event_type=EventType.ANNOUNCEMENT,
        occurred_at=datetime(2026, 12, 10),
        trigger_reason="量价异动叠加股东减持公告",
        source_ids=[s1.source_id, s2.source_id, s3.source_id],
    )
    return event, [s1, s2, s3]


class _AdversarialClient:
    """Role- and round-aware mock LLM producing valid v3 multi-round adversarial JSON."""

    def __init__(self, *, concede_in_r2: bool = False) -> None:
        self.chat = SimpleNamespace(completions=self)
        self.concede_in_r2 = concede_in_r2
        self.calls: list[dict[str, object]] = []
        self._lock = threading.Lock()

    def create(self, **kwargs):
        user_msg = json.loads(kwargs["messages"][-1]["content"])
        role = user_msg.get("role", "research_manager")
        debate_round = user_msg.get("debate_round")
        debate_stage = user_msg.get("debate_stage")
        with self._lock:
            self.calls.append({
                "role": role,
                "debate_round": debate_round,
                "debate_stage": debate_stage,
                "model": kwargs.get("model"),
                "max_tokens": kwargs.get("max_tokens"),
            })

        sources = user_msg["sources"]
        s_by_title = {item["title"]: item["source_id"] for item in sources}
        s_tech = s_by_title.get("技术面日线与量价包", user_msg["allowed_source_ids"][0])
        s_fin = s_by_title.get("三季报财务事实包", user_msg["allowed_source_ids"][0])
        s_news = s_by_title.get("股东减持计划公告", user_msg["allowed_source_ids"][0])

        if role == "technical_analyst":
            payload = {
                "summary": "均线多头且放量。",
                "findings": [{"claim": "MA5 上穿 MA20 且量比放大至 1.6。", "evidence_ids": [s_tech]}],
                "data_gaps": [],
                "uncertainties": ["量能持续性待观察"],
                "confidence": 0.78,
            }
        elif role == "fundamental_analyst":
            payload = {
                "summary": "营收增长但经营现金流承压。",
                "findings": [{"claim": "三季报营收同比增长 18%，但经营现金流净额为负。", "evidence_ids": [s_fin]}],
                "data_gaps": [],
                "uncertainties": ["回款节奏待核验"],
                "confidence": 0.74,
            }
        elif role == "news_event_analyst":
            payload = {
                "summary": "存在重要股东减持计划公告。",
                "findings": [{"claim": "持股 5% 以上股东公告拟减持不超过 1%。", "evidence_ids": [s_news]}],
                "data_gaps": [],
                "uncertainties": ["实际减持节奏不确定"],
                "confidence": 0.85,
            }
        elif role in {"bull_researcher", "bear_researcher"}:
            upstream = user_msg["upstream_claims"]
            by_agent = {}
            for item in upstream:
                by_agent.setdefault(item["agent_name"], []).append(item)

            if debate_stage == "opening":
                if role == "bull_researcher":
                    tech_c = by_agent["technical_analyst"][0]
                    payload = {
                        "summary": "多头立论：技术面量价配合且营收保持两位数增速。",
                        "findings": [{
                            "claim": "短期趋势走强，量比 1.6 配合均线金叉形成正向关注基础。",
                            "evidence_ids": tech_c["evidence_ids"],
                            "upstream_claim_ids": [tech_c["claim_id"]],
                            "relation": "open",
                            "invalidation_condition": "若放量跌破 MA20 且量比回落至 0.8 以下则趋势失效。",
                        }],
                        "data_gaps": [],
                        "uncertainties": ["需观察后续量能"],
                        "confidence": 0.72,
                    }
                else:
                    # Bear independently opens using NEWS + FUNDAMENTAL (not Bull's tech claim!)
                    news_c = by_agent["news_event_analyst"][0]
                    fin_c = by_agent["fundamental_analyst"][0]
                    payload = {
                        "summary": "空头独立立论：现金流为负叠加重要股东减持压制。",
                        "findings": [{
                            "claim": "经营现金流为负且持股 5% 以上股东拟减持，供给压力与盈利质量双重承压。",
                            "evidence_ids": list(dict.fromkeys([*news_c["evidence_ids"], *fin_c["evidence_ids"]])),
                            "upstream_claim_ids": [news_c["claim_id"], fin_c["claim_id"]],
                            "relation": "open",
                            "invalidation_condition": "若减持终止且经营现金流转正则该风险缓解。",
                        }],
                        "data_gaps": [],
                        "uncertainties": ["减持时间窗口未明"],
                        "confidence": 0.79,
                    }
            else:
                # Rebuttal round: explicitly target opposing claims from earlier round
                opponent = "bear_researcher" if role == "bull_researcher" else "bull_researcher"
                opp_claims = [
                    item for item in upstream
                    if item["agent_name"] == opponent and item.get("debate_round", 0) < debate_round
                ]
                target = opp_claims[-1]
                if role == "bull_researcher":
                    fin_c = by_agent["fundamental_analyst"][0]
                    rel = "concede" if self.concede_in_r2 else "rebut"
                    payload = {
                        "summary": "多头回应空头关于减持与现金流的质疑。",
                        "findings": [{
                            "claim": (
                                "承认现金流与减持构成阶段性压力，但营收 18% 增长说明业务需求仍在扩张。"
                                if rel == "concede"
                                else "空头强调现金流承压，但营收同比 18% 增长仍显示核心业务具备扩张动能。"
                            ),
                            "evidence_ids": list(dict.fromkeys([*fin_c["evidence_ids"], *target["evidence_ids"]])),
                            "upstream_claim_ids": [fin_c["claim_id"]],
                            "target_claim_ids": [target["claim_id"]],
                            "relation": rel,
                            "invalidation_condition": "若后续季度营收增速同步回落至个位数则反驳失效。",
                        }],
                        "data_gaps": [],
                        "uncertainties": ["需追踪下一期现金流"],
                        "confidence": 0.65,
                    }
                else:
                    # Bear cross-examines Bull using cross-domain fundamental + news counter-evidence!
                    news_c = by_agent["news_event_analyst"][0]
                    payload = {
                        "summary": "空头反驳多头趋势论点：放量背后叠加重要股东减持窗口。",
                        "findings": [{
                            "claim": "多头依赖均线金叉与放量，但在大股东拟减持公告背景下放量未必代表纯增量资金承接。",
                            "evidence_ids": list(dict.fromkeys([*news_c["evidence_ids"], *target["evidence_ids"]])),
                            "upstream_claim_ids": [news_c["claim_id"]],
                            "target_claim_ids": [target["claim_id"]],
                            "relation": "rebut",
                            "invalidation_condition": "若减持窗口平稳消化且股价站稳前高则该质疑减弱。",
                        }],
                        "data_gaps": [],
                        "uncertainties": ["减持落地节奏待跟踪"],
                        "confidence": 0.8,
                    }
        else:
            # Research Manager adjudication with structured debate_verdict
            all_assessments = user_msg["assessments"]
            bull_cids = [
                c["claim_id"]
                for a in all_assessments if a["agent_name"] == "bull_researcher"
                for c in a["claim_evidence"]
            ]
            bear_cids = [
                c["claim_id"]
                for a in all_assessments if a["agent_name"] == "bear_researcher"
                for c in a["claim_evidence"]
            ]
            first_cid = user_msg["allowed_claim_ids"][0]
            payload = {
                "final_summary": "关键事实：短期技术面放量金叉、营收增长18%，但现金流为负且存在股东减持公告。核心分歧：趋势与营收扩张能否抵消现金流及减持压力。缺失信息：减持实际执行进度与下季回款。",
                "key_facts": [
                    {
                        "claim": "技术面出现均线金叉与放量，但叠加重要股东减持公告与负现金流。",
                        "evidence_ids": [s_tech, s_fin, s_news],
                        "upstream_claim_ids": list(dict.fromkeys([first_cid, *bull_cids[:1], *bear_cids[:1]])),
                    }
                ],
                "disagreement": "多头看重趋势放量与营收增长，空头指出负现金流与减持供给压力。",
                "data_gaps": ["减持实施进度尚未披露"],
                "confidence": 0.75,
                "executive_brief": {
                    "headline": "盈利韧性仍待验证", "verdict_tag": "分歧持续", "core_thesis": "跟踪财报。",
                },
                "debate_verdict": {
                    "consensus_points": ["营收保持 18% 增长，且大股东减持与经营现金流为负均属已证实事实。"],
                    "issues": [
                        {
                            "topic": "放量金叉趋势能否抵消大股东减持与现金流承压",
                            "bull_claim_ids": bull_cids[:2],
                            "bear_claim_ids": bear_cids[:2],
                            "evidence_assessment": "空头引用的减持公告与负现金流属于硬披露事实，证据约束力略强于短期技术金叉。",
                            "verdict": "bear_stronger",
                            "resolution_condition": "观察未来 20 个交易日减持消化情况及下一季经营现金流是否转正。",
                        }
                    ],
                    "key_watch_triggers": ["减持进展公告", "下期经营现金流是否转正", "MA20 支撑有效性"],
                },
            }

        return SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(content=json.dumps(payload, ensure_ascii=False)),
                    finish_reason="stop",
                )
            ]
        )


def test_two_round_adversarial_debate_runs_parallel_opening_rebuttal_and_verdict() -> None:
    event, sources = _event_and_sources()
    client = _AdversarialClient()
    workflow = LiveResearchWorkflow(client=client, model="deepseek-v4-pro", max_tokens=16384, debate_rounds=2)

    brief = workflow.invoke(event, sources)

    # Round 1 & Round 2 both executed for Bull and Bear
    debate_calls = [
        (c["role"], c["debate_round"], c["debate_stage"])
        for c in client.calls
        if c["role"] in {"bull_researcher", "bear_researcher"}
    ]
    assert ("bull_researcher", 1, "opening") in debate_calls
    assert ("bear_researcher", 1, "opening") in debate_calls
    assert ("bull_researcher", 2, "rebuttal") in debate_calls
    assert ("bear_researcher", 2, "rebuttal") in debate_calls
    assert all(c["debate_round"] != 3 for c in client.calls if c["debate_round"])

    # Verify independent Bear opening (cited news & fundamental, NOT Bull!) and targeted Round 2 rebuttals
    bear_r1 = next(a for a in brief.assessments if a.agent_name == "bear_researcher" and a.debate_round == 1)
    assert bear_r1.claim_evidence[0].claim_id == "bear-r1-1"
    assert set(bear_r1.claim_evidence[0].upstream_claim_ids) == {"news-1", "fundamental-1"}
    assert bear_r1.claim_evidence[0].relation == "open"

    bull_r2 = next(a for a in brief.assessments if a.agent_name == "bull_researcher" and a.debate_round == 2)
    assert bull_r2.claim_evidence[0].claim_id == "bull-r2-1"
    assert bull_r2.claim_evidence[0].target_claim_ids == ["bear-r1-1"]
    assert "bear-r1-1" in bull_r2.claim_evidence[0].upstream_claim_ids
    assert bull_r2.claim_evidence[0].relation == "rebut"

    bear_r2 = next(a for a in brief.assessments if a.agent_name == "bear_researcher" and a.debate_round == 2)
    assert bear_r2.claim_evidence[0].target_claim_ids == ["bull-r1-1"]
    # Cross-domain counter-evidence (news-1) cited by Bear against Bull's technical claim!
    assert "news-1" in bear_r2.claim_evidence[0].upstream_claim_ids

    # Structured Manager Verdict remapped to real claim IDs
    assert brief.disclaimer == "本简报仅供研究参考，不构成任何投资建议或交易指引。"
    legacy = brief.model_copy(update={"disclaimer": "历史声明"})
    restored = ResearchBrief.model_validate_json(legacy.model_dump_json(exclude={"executive_brief"}))
    assert restored.executive_brief is None
    assert restored.disclaimer == "历史声明"
    assert brief.executive_brief is not None
    assert brief.executive_brief.headline == "盈利韧性仍待验证"
    assert brief.debate_verdict is not None
    assert brief.debate_verdict.rounds_completed == 2
    assert brief.debate_verdict.stopped_reason == "max_rounds"
    assert len(brief.debate_verdict.issues) == 1
    assert brief.debate_verdict.issues[0].verdict == "bear_stronger"
    assert "bull-r1-1" in brief.debate_verdict.issues[0].bull_claim_ids
    assert "bear-r1-1" in brief.debate_verdict.issues[0].bear_claim_ids
    assert brief.evidence_completeness == 1.0


def test_single_round_fast_debate_skips_rebuttals() -> None:
    event, sources = _event_and_sources()
    client = _AdversarialClient()
    workflow = LiveResearchWorkflow(client=client, model="deepseek-flash", debate_rounds=1)

    brief = workflow.invoke(event, sources)

    assert not any(c["debate_stage"] == "rebuttal" for c in client.calls)
    assert brief.debate_verdict is not None
    assert brief.debate_verdict.rounds_completed == 1
    assert brief.debate_verdict.stopped_reason == "max_rounds"


def test_three_round_debate_stops_early_when_conceded_in_round_two() -> None:
    event, sources = _event_and_sources()
    client = _AdversarialClient(concede_in_r2=True)
    workflow = LiveResearchWorkflow(client=client, model="deepseek-v4-pro", debate_rounds=3)

    brief = workflow.invoke(event, sources)

    assert not any(c["debate_round"] == 3 for c in client.calls)
    assert brief.debate_verdict is not None
    assert brief.debate_verdict.rounds_completed == 2
    assert brief.debate_verdict.stopped_reason == "converged"


def test_v3_validation_rejects_same_round_or_wrong_role_target_and_verdict_mismatch() -> None:
    event, sources = _event_and_sources()
    source_map = {s.source_id: s for s in sources}
    tech = AgentAssessment(
        agent_name="technical_analyst", stance="neutral", summary="技术", claims=["技术结论"],
        claim_evidence=[ClaimEvidence(claim_id="technical-1", claim="技术结论", evidence_ids=["src-tech"])],
        evidence_ids=["src-tech"], confidence=0.8,
    )
    bull_r1 = AgentAssessment(
        agent_name="bull_researcher", stance="support", summary="多头", claims=["多头立论"],
        claim_evidence=[ClaimEvidence(
            claim_id="bull-r1-1", claim="多头立论", evidence_ids=["src-tech"],
            upstream_claim_ids=["technical-1"], debate_round=1, relation="open",
        )],
        evidence_ids=["src-tech"], confidence=0.7, debate_round=1, debate_stage="opening",
    )
    # Invalid rebuttal: targets own claim instead of opponent
    bad_bull_r2 = AgentAssessment(
        agent_name="bull_researcher", stance="support", summary="无效反驳", claims=["自言自语"],
        claim_evidence=[ClaimEvidence(
            claim_id="bull-r2-1", claim="自言自语", evidence_ids=["src-tech"],
            upstream_claim_ids=["bull-r1-1"], target_claim_ids=["bull-r1-1"],
            debate_round=2, relation="rebut",
        )],
        evidence_ids=["src-tech"], confidence=0.5, debate_round=2, debate_stage="rebuttal",
    )
    violations = claim_lineage_violations([tech, bull_r1, bad_bull_r2])
    assert any("target" in msg for msg in violations)

    # Invalid DebateVerdict citing bull claim inside bear_claim_ids
    bad_brief = ResearchBrief(
        brief_id="brief-bad-verdict",
        event=event,
        assessments=[tech, bull_r1],
        final_summary="摘要",
        risk_level=RiskLevel.MEDIUM,
        evidence_completeness=1.0,
        debate_verdict=DebateVerdict(
            rounds_completed=1,
            stopped_reason="max_rounds",
            issues=[DebateIssueVerdict(
                topic="测试议题",
                bull_claim_ids=[],
                bear_claim_ids=["bull-r1-1"],
                evidence_assessment="错误引用",
                verdict="balanced",
                resolution_condition="条件",
            )],
        ),
    )
    with pytest.raises(ValueError, match="bear_claim_id is invalid"):
        validate_evidence_chain(source_map, bad_brief)


ROLES = ("bull_researcher", "bear_researcher")


def _round_state(rounds=1, limit=3):
    event, sources = _event_and_sources()
    ids = [s.source_id for s in sources[:2]]

    def node(role, cid, number=None, target=None):
        relation = ("rebut" if target else "open") if number else None
        return AgentAssessment(
            agent_name=role, stance="neutral", summary=cid, claims=[cid], confidence=.7,
            outcome="ok", debate_round=number, evidence_ids=ids, claim_evidence=[ClaimEvidence(
                claim=cid, claim_id=cid, evidence_ids=ids, debate_round=number, relation=relation,
                upstream_claim_ids=[target or "domain"] if number else [],
                target_claim_ids=[target] if target else [],
            )],
        )

    assessments = [node("technical_analyst", "domain")]
    for number in range(1, rounds + 1):
        for i, role in enumerate(ROLES):
            target = f"side{1-i}-{number-1}" if number > 1 else None
            assessments.append(node(role, f"side{i}-{number}", number, target))
    return dict(event=event, sources={s.source_id: s for s in sources}, assessments=assessments,
                debate_round=rounds, max_debate_rounds=limit)


def _moderate(state):
    from finscope.graph.live import _make_debate_moderator_node

    return _make_debate_moderator_node(completed_round=state["debate_round"])(state)


@pytest.mark.parametrize("manager", ["research_manager", "llm_synthesizer"])
@pytest.mark.parametrize("complete", [True, False])
def test_guarded_text_and_manager_gaps_are_idempotent(manager, complete):
    from finscope.graph.validation import evaluate_debate_integrity, guarded_brief

    state = _round_state()
    if not complete:
        state["assessments"].pop()
    first = DebateIssueVerdict(
        topic="完整议题", evidence_assessment="完整评估", resolution_condition="后续核验条件",
        verdict="balanced", bull_claim_ids=["side0-1"], bear_claim_ids=["side1-1"],
    )
    second = first.model_copy(update={
        "topic": "多头显著占优", "resolution_condition": "延续多头显著占优",
        "evidence_assessment": "多头显著占优", "bear_claim_ids": [],
    })
    verdict = DebateVerdict(rounds_completed=1, issues=[first, second])
    note = evaluate_debate_integrity(state["assessments"], verdict, sources=state["sources"]).note
    editor = AgentAssessment(
        agent_name=manager, stance="neutral", summary="多头显著占优", confidence=.5,
        uncertainties=["核心分歧：多头显著占优", "未覆盖账龄", note, "核心分歧：继续占优", "reason_code=degraded"],
    )
    original = ResearchBrief(
        brief_id="review", event=state["event"], assessments=[*state["assessments"], editor],
        debate_verdict=verdict, final_summary="多头显著占优", risk_level=RiskLevel.MEDIUM,
        evidence_completeness=1,
    )
    guarded = guarded_brief(original, sources=state["sources"])
    assert guarded == guarded_brief(guarded, sources=state["sources"])
    validate_evidence_chain(state["sources"], guarded)
    assert original.assessments[-1].uncertainties[0] == "核心分歧：多头显著占优"
    assert guarded.assessments[-1].uncertainties == [note, "未覆盖账龄", "reason_code=degraded"]
    assert "多头显著占优" not in guarded.model_dump_json()
    assert guarded.debate_verdict.restricted_issue_count == (1 if complete else 2)
    for idx, issue in enumerate(guarded.debate_verdict.issues, 1):
        if complete and idx == 1:
            assert issue == first
            continue
        assert issue.topic == f"第 {idx} 项待核验议题（双边依据不足）"
        assert issue.resolution_condition == "需补充完整双边可核验来源与有效多空论据后重新评估。"
        assert issue.evidence_assessment == note
        assert issue.verdict == "insufficient_evidence"


def test_no_speaker_history_is_unknown_only_without_explicit_failure():
    from finscope.graph.validation import evaluate_debate_integrity, guarded_brief

    state = _round_state()
    domain = state["assessments"][:1]
    verdict = DebateVerdict(rounds_completed=1)
    brief = ResearchBrief(
        brief_id="legacy", event=state["event"], assessments=domain, debate_verdict=verdict,
        final_summary="旧版摘要", risk_level=RiskLevel.MEDIUM, evidence_completeness=1,
    )
    audit = evaluate_debate_integrity(brief)
    assert audit.stop_detail is None and audit.debate_complete is False
    assert audit.note == "历史记录无法确认双边完整性，未完成双边辩论，本次不作多空比较。"
    guarded = guarded_brief(brief, sources=state["sources"])
    assert guarded_brief(guarded, sources=state["sources"]) == guarded
    validate_evidence_chain(state["sources"], guarded)
    assert evaluate_debate_integrity(domain, verdict, through_round=1).stop_detail == "missing_node"
    assert evaluate_debate_integrity(state["assessments"][:2], verdict).stop_detail == "missing_node"
    for explicit in ({"stop_detail": "missing_node"}, {"debate_complete": False},
                     {"stopped_reason": "insufficient_upstream"}):
        assert evaluate_debate_integrity(domain, verdict.model_copy(update=explicit)).stop_detail == "missing_node"


@pytest.mark.parametrize("limit", [1, 3])
@pytest.mark.parametrize("case,code", [
    ("valid", None), ("unknown", "unknown_claim_alias"), ("missing", "missing_domain_claim"),
    ("partial", "missing_required_source"), ("source", "unknown_source_alias"),
    ("empty", "empty_without_gap"), ("mixed", "missing_domain_claim"),
    ("target", "opening_target_forbidden"), ("repair", None),
])
def test_real_opening_contract(monkeypatch, limit, case, code):
    from finscope.agents import llm_nodes
    from finscope.services.research_telemetry import register_telemetry_sink

    state = _round_state(limit=limit)
    state["assessments"].pop()
    good = dict(claim="fact", evidence_ids=["S1", "S2"], upstream_claim_ids=["C1"], relation="open")
    missing = dict(good, upstream_claim_ids=[])
    variants = {
        "unknown": [dict(good, upstream_claim_ids=["C99"])], "missing": [missing],
        "partial": [dict(good, evidence_ids=["S1"])], "source": [dict(good, evidence_ids=["S99"])],
        "empty": [], "mixed": [good, dict(missing, claim="second")],
        "target": [dict(missing, target_claim_ids=["C1"])], "repair": [missing],
    }
    calls, events = [], []

    def invoke(client, request, **kwargs):
        findings = [good] if calls and case == "repair" else variants.get(case, [good])
        calls.append(request)
        return json.dumps(dict(summary="fact", confidence=.7, findings=findings, uncertainties=[" "],
                               outcome="ok", validation_code="forged")), "stop"

    monkeypatch.setattr(llm_nodes, "_invoke_chat_completion", invoke)
    with register_telemetry_sink(events.append):
        result = llm_nodes.request_llm_assessment(
            client=None, state=state, model="test", agent_name=ROLES[1], stance="risk",
            debate_round=1, debate_stage="opening",
        )
        state["assessments"].append(result)
        decision = _moderate(state)
    assert len(calls) == (1 if case == "valid" else 2)
    assert result.validation_code == code
    assert result.outcome == ("invalid_output" if code else "ok")
    assert len(result.claim_evidence) == int(code is None)
    assert events[-1]["bear_valid_count"] == int(code is None)
    if code:
        assert decision["debate_stopped_reason"] == "insufficient_upstream"
        assert events[1]["exhausted"] and events[1]["validation_code"] == code
    elif limit == 1:
        assert decision["debate_complete"]
    else:
        assert decision["debate_continue"] and "debate_stopped_reason" not in decision
    if case == "mixed":
        assert events[0]["item_index"] == 1
    if case == "repair":
        assert events[0]["validation_code"] == "missing_domain_claim" and events[1]["passed"]
    if case == "empty":
        assert "data_gaps" in calls[1]["messages"][0]["content"]


@pytest.mark.parametrize("number", [1, 2, 3])
@pytest.mark.parametrize("side", [0, 1])
@pytest.mark.parametrize("failure", [
    "missing_node", "duplicate", "no_upstream", "abstained", "invalid_output", "broken", "no_id",
])
def test_failure_precedes_limit(number, side, failure):
    state = _round_state(number, number)
    nodes = state["assessments"]
    node = nodes[side-2]
    if failure == "missing_node":
        nodes.remove(node)
    elif failure == "duplicate":
        nodes.append(node.model_copy(update={"summary": "conflict", "claim_evidence": []}))
    elif failure == "broken":
        node.claim_evidence[0].upstream_claim_ids = ["unknown"]
    elif failure == "no_id":
        node.claim_evidence[0].claim_id = None
    else:
        node.outcome = failure
        node.claim_evidence = []
    decision = _moderate(state)
    assert decision["debate_stopped_reason"] == "insufficient_upstream"
    assert decision["debate_last_complete_round"] == number - 1
    assert decision["debate_affected_roles"] == [ROLES[side]]
    assert decision["debate_stop_detail"] == (
        "invalid_output" if failure in ("duplicate", "broken", "no_id") else failure
    )


@pytest.mark.parametrize("number,limit,relations,detail", [
    (1, 1, ("open", "open"), "max_rounds"), (2, 2, ("concede", "defend"), "max_rounds"),
    (3, 3, ("rebut", "defend"), "max_rounds"), (2, 3, ("defend", "concede"), "conceded"),
    (2, 3, ("concede", "rebut"), "conceded"), (2, 3, ("defend", "defend"), "no_new_evidence"),
    (2, 3, ("defend", "rebut"), None),
])
def test_moderator_complete_round(number, limit, relations, detail):
    state = _round_state(number, limit)
    for node, relation in zip(state["assessments"][-2:], relations):
        node.claim_evidence[0].relation = relation
    result = _moderate(state)
    assert result["debate_stop_detail"] == detail
    assert result["debate_continue"] == (detail is None)
    assert result["debate_complete"] == bool(detail)
    assert result["debate_last_complete_round"] == number


@pytest.mark.parametrize("failure", ["both", "single", "late", "absent_verdict", "issue"])
def test_final_guard_independent_of_manager(failure):
    from finscope.agents.nodes import research_brief_node
    from finscope.graph.validation import guarded_brief

    state = _round_state(2 if failure == "late" else 1)
    state.update(final_summary="unsafe", evidence_completeness=1)
    if failure != "issue":
        for node in state["assessments"][-(2 if failure == "both" else 1):]:
            node.outcome = "abstained" if failure == "single" else "invalid_output"
            node.claim_evidence = []
            node.claims = []
    if failure != "absent_verdict":
        issue = DebateIssueVerdict(topic="topic", evidence_assessment="unsafe", verdict="balanced",
                                   resolution_condition="check", bull_claim_ids=["side0-1"],
                                   bear_claim_ids=["side1-1"])
        state["debate_verdict"] = DebateVerdict(
            rounds_completed=state["debate_round"], consensus_points=["unsafe"],
            issues=[issue, issue.model_copy(update={"bear_claim_ids": ["side0-1", "unknown"]})],
        )
    brief = research_brief_node(state)["brief"]
    verdict = brief.debate_verdict
    assert verdict.debate_complete == (failure == "issue")
    assert "unsafe" not in brief.final_summary
    assert brief.evidence_completeness == 1 and guarded_brief(brief) == brief
    if failure == "single":
        assert "未找到可核验" in brief.final_summary
    if failure == "late":
        assert verdict.last_complete_round == 1
    if failure != "absent_verdict":
        assert verdict.restricted_issue_count == (1 if failure == "issue" else 2)
        assert not verdict.issues[1].bear_claim_ids
        assert verdict.issues[1].verdict == "insufficient_evidence"
        if failure != "issue":
            assert not verdict.consensus_points
    validate_evidence_chain(state["sources"], brief)


@pytest.mark.parametrize("bad", ["C99", "C2", None])
@pytest.mark.parametrize("verdict", ["bull_stronger", "bear_stronger", "balanced"])
def test_manager_audits_each_issue_without_retry(monkeypatch, bad, verdict):
    from finscope.agents import llm_nodes
    from finscope.services.research_telemetry import register_telemetry_sink

    state = _round_state(limit=1)
    state.update(_moderate(state))
    good = dict(topic="topic", evidence_assessment="comparison", verdict=verdict,
                resolution_condition="condition", bull_claim_ids=["C2"], bear_claim_ids=["C3"])
    invalid = dict(good, topic="invalid", bear_claim_ids=["C3", bad] if bad else [])
    payload = dict(final_summary="unsafe", confidence=.6, disagreement="dispute",
                   debate_verdict=dict(issues=[good, invalid], consensus_points=[]))
    events, calls = [], []

    def invoke(client, request, **kwargs):
        calls.append(request)
        return json.dumps(payload), "stop"

    monkeypatch.setattr(llm_nodes, "_invoke_chat_completion", invoke)
    with register_telemetry_sink(events.append):
        summary, _, checked, executive = llm_nodes.request_llm_synthesis_full(
            client=None, model="test", max_tokens=4096, state=state,
        )
    assert len(calls) == 1 and checked.debate_complete
    assert checked.issues[0].verdict == verdict
    assert checked.issues[1].verdict == "insufficient_evidence"
    assert checked.issues[1].bear_claim_ids == (["side1-1"] if bad else [])
    assert checked.issues[1].evidence_assessment != "comparison"
    assert summary != "unsafe" and executive is None
    assert checked.restricted_issue_count == 1
    assert next(e for e in events if e["event_type"] == "debate_adjudication_audited")[
        "restricted_issue_count"
    ] == 1


def test_missing_both_speakers_without_manager_verdict():
    from finscope.agents.nodes import research_brief_node

    state = _round_state(limit=1)
    state["assessments"] = state["assessments"][:1]
    state.update(_moderate(state))
    assert state["debate_affected_roles"] == list(ROLES)
    brief = research_brief_node(state)["brief"]
    assert brief.debate_verdict.stop_detail == "missing_node"
    assert brief.debate_verdict.last_complete_round == 0
    assert "未完成双边辩论" in brief.final_summary


def test_missing_source_projection_is_not_attributed_to_model(monkeypatch):
    from finscope.agents import llm_nodes

    state = _round_state()
    del state["sources"]["src-tech"]
    monkeypatch.setattr(llm_nodes, "_invoke_chat_completion", lambda *a, **kw: pytest.fail("LLM request"))
    result = llm_nodes.request_llm_assessment(
        client=None, state=state, model="test", agent_name=ROLES[1], stance="risk",
        debate_round=1, debate_stage="opening",
    )
    assert result.outcome == "no_upstream" and result.validation_code is None


@pytest.mark.parametrize("role,stage,available", [
    ("technical_analyst", None, True),
    ("fundamental_analyst", None, True),
    ("news_event_analyst", None, True),
    *[(role, stage, True) for role in ROLES for stage in (None, "opening", "rebuttal")],
    (ROLES[0], "opening", False), (ROLES[1], "rebuttal", False),
])
def test_generated_example_passes_actual_assessment_contract(monkeypatch, role, stage, available):
    from finscope.agents import llm_nodes

    state = _round_state()
    if not available or role not in ROLES:
        state["assessments"] = []
    calls = []

    def echo_example(client, request, **kwargs):
        system, user = (message["content"] for message in request["messages"])
        assert "禁止照抄示例文案" in system and "公告披露了计划" not in system
        example = system.split("最小JSON示例：", 1)[1].splitlines()[0]
        calls.append((json.loads(user), json.loads(example)))
        return example, "stop"

    monkeypatch.setattr(llm_nodes, "_invoke_chat_completion", echo_example)
    result = llm_nodes.request_llm_assessment(
        client=None, model="test", state=state, agent_name=role, stance="neutral", debate_stage=stage,
        debate_round={"opening": 1, "rebuttal": 2}.get(stage),
    )
    assert len(calls) == 1 and result.validation_code is None
    assert result.outcome == ("ok" if available else "no_upstream")
    payload, example = calls[0]
    if available and stage == "opening":
        finding = example["findings"][0]
        assert finding["upstream_claim_ids"] == payload["allowed_domain_claim_ids"] == ["C1"]
        assert finding["target_claim_ids"] == payload["allowed_target_claim_ids"] == []
        assert finding["evidence_ids"] == ["S1", "S2"] and finding["relation"] == "open"
        assert "1~4" in payload["instruction"]
    if available and stage == "rebuttal":
        expected = ["C3"] if role == ROLES[0] else ["C2"]
        assert example["findings"][0]["target_claim_ids"] == payload["allowed_target_claim_ids"] == expected
        claim = result.claim_evidence[0]
        assert claim.target_claim_ids == claim.upstream_claim_ids
    if not available:
        assert not example["findings"] and example["data_gaps"]


@pytest.mark.parametrize("stage,patch,code,field,expected", [
    ("opening", {"upstream_claim_ids": []}, "missing_domain_claim", "upstream_claim_ids", "C1"),
    ("opening", {"upstream_claim_ids": ["C1", "C2"]}, "missing_domain_claim", "upstream_claim_ids", "C1"),
    ("opening", {"upstream_claim_ids": ["C999"]}, "unknown_claim_alias", "upstream_claim_ids", "C1"),
    ("opening", {"evidence_ids": ["S1"]}, "missing_required_source", "evidence_ids", "S2"),
    ("opening", {"evidence_ids": ["S999"]}, "unknown_source_alias", "evidence_ids", "S1"),
    ("opening", {"evidence_ids": ["S3"]}, "source_not_visible", "evidence_ids", "S2"),
    ("opening", {"target_claim_ids": ["C1"]}, "opening_target_forbidden", "target_claim_ids", "[]"),
    ("rebuttal", {"target_claim_ids": ["C999"]}, "unknown_claim_alias", "target_claim_ids", "C2"),
    ("rebuttal", {"target_claim_ids": ["C3"]}, "wrong_target_role", "target_claim_ids", "C2"),
    ("rebuttal", {"target_claim_ids": ["C1"]}, "wrong_target_role", "target_claim_ids", "C2"),
    ("rebuttal", {"target_claim_ids": ["C4"]}, "wrong_target_round", "target_claim_ids", "C2"),
    ("rebuttal", {"upstream_claim_ids": ["C2"]}, "missing_domain_claim", "upstream_claim_ids", "C1"),
    ("rebuttal", {"relation": "open"}, "invalid_relation", "relation", "concede"),
    ("rebuttal", {"relation": None}, "invalid_relation", "relation", "rebut"),
    ("opening", None, "empty_without_gap", "data_gaps", "uncertainties"),
])
def test_one_frozen_repair(monkeypatch, caplog, stage, patch, code, field, expected):
    import logging
    from finscope.agents import llm_nodes
    from finscope.services.research_telemetry import register_telemetry_sink

    state = _round_state(2)
    projected, calls, events = [], [], []
    project = llm_nodes._prompt_sources

    def project_once(*args, **kwargs):
        projected.append(kwargs["protected_source_ids"])
        return [row for row in project(*args, **kwargs) if row["source_id"] != "S3"]

    def invoke(client, request, **kwargs):
        system, user = (message["content"] for message in request["messages"])
        calls.append((system, json.loads(user)))
        good = dict(claim="verified", upstream_claim_ids=["C1"], evidence_ids=["S1", "S2"],
                    relation="open" if stage == "opening" else "rebut",
                    target_claim_ids=[] if stage == "opening" else ["C2"])
        if len(calls) == 1:
            state["sources"].clear()
            state["assessments"].clear()
            findings = [] if patch is None else [good, dict(good, claim="bad-secret", **patch)]
        else:
            findings = [dict(good, claim="revised")]
        return json.dumps(dict(summary="raw-secret", confidence=.7, findings=findings)), "stop"

    monkeypatch.setattr(llm_nodes, "_prompt_sources", project_once)
    monkeypatch.setattr(llm_nodes, "_invoke_chat_completion", invoke)
    with register_telemetry_sink(events.append), caplog.at_level(logging.INFO, logger="finscope.research.telemetry"):
        result = llm_nodes.request_llm_assessment(
            client=None, model="test", state=state, agent_name=ROLES[1], stance="risk",
            debate_stage=stage, debate_round=1 if stage == "opening" else 2,
        )
    assert projected == [frozenset({"src-tech", "src-fin"})]
    assert len(calls) == 2 and calls[0][1] == dict(calls[1][1], repair_attempt=0)
    assert calls[1][1]["repair_attempt"] == 1
    hint = calls[1][0].split("这是受限修订：")[1]
    assert field in hint and expected in hint
    assert patch is None or "第 2 条" in hint
    assert not any(secret in hint for secret in ("S3", "C999", "S999", "bad-secret"))
    assert result.outcome == "ok" and result.validation_code is None and result.claims == ["revised"]
    assert result.evidence_ids == ["src-fin", "src-tech"]
    assert events[0]["validation_code"] == code and events[1]["passed"]
    assert not any(secret in caplog.text + json.dumps(events)
                   for secret in ("bad-secret", "raw-secret", "C999", "S999", "最小JSON示例", hint, "S2"))


@pytest.mark.parametrize("recover", [True, False])
def test_required_union_deduplicated_without_silent_completion(monkeypatch, recover):
    from finscope.agents import llm_nodes
    from finscope.services.research_telemetry import register_telemetry_sink

    state = _round_state()
    domain = state["assessments"][0]
    domain.claims.append("second")
    domain.claim_evidence.append(ClaimEvidence(
        claim_id="other", claim="second", evidence_ids=["src-fin", "src-news"],
    ))
    events, prompts = [], []

    def invoke(client, request, **kwargs):
        prompts.append(request["messages"][0]["content"])
        ids = ["S2", "S1", "S3", "S2"] if recover and len(prompts) == 2 else ["S2"]
        return json.dumps(dict(summary="fact", confidence=.7, findings=[dict(
            claim="claim", evidence_ids=ids, upstream_claim_ids=["C1", "C2"], relation="open",
        )])), "stop"

    monkeypatch.setattr(llm_nodes, "_invoke_chat_completion", invoke)
    with register_telemetry_sink(events.append):
        result = llm_nodes.request_llm_assessment(
            client=None, state=state, model="test", agent_name=ROLES[1], stance="risk",
            debate_round=1, debate_stage="opening",
        )
    assert len(prompts) == 2
    hint = prompts[1].split("这是受限修订：")[1]
    assert "S1" in hint and "S3" in hint and "S2" not in hint
    assert events[0]["required_count"] == 3 and events[0]["missing_count"] == 2
    if recover:
        assert result.outcome == "ok" and len(result.claim_evidence[0].evidence_ids) == 3
    else:
        assert not result.claim_evidence and result.outcome == "invalid_output"
        assert result.validation_code == "missing_required_source" and events[-1]["exhausted"]


@pytest.mark.parametrize("stage,number,code", [
    ("opening", 1, "structured_contract_invalid"),
    ("opening", 2, "invalid_relation"),
    ("rebuttal", 1, "invalid_relation"),
])
def test_phase_or_split_evidence_cannot_bypass_the_contract(monkeypatch, stage, number, code):
    from finscope.agents import llm_nodes

    row = dict(claim="claim", evidence_ids=["S1"], upstream_claim_ids=["C1"], relation="open")
    if number == 1 and stage == "opening":
        response = dict(summary="fact", claims=[row], claim_evidence=[dict(row, evidence_ids=["S2"])])
    else:
        response = dict(summary="gap", findings=[], data_gaps=["gap"])
    monkeypatch.setattr(llm_nodes, "_invoke_chat_completion", lambda *a, **kw: (json.dumps(response), "stop"))
    result = llm_nodes.request_llm_assessment(
        client=None, model="test", state=_round_state(), agent_name=ROLES[0], stance="support",
        debate_round=number, debate_stage=stage,
    )
    assert result.outcome == "invalid_output" and result.validation_code == code
    assert not result.claim_evidence

@pytest.mark.parametrize("size,missing", [(21, 9), (4, 1), (2, 1)])
@pytest.mark.parametrize("mode", ["explicit", "partial", "unrelated", "direct_unknown"])
def test_explicit_evidence_groups_are_exact_and_never_inferred(monkeypatch, size, missing, mode):
    from finscope.agents import llm_nodes as llm

    state = _round_state()
    ids = []
    for i in range(size):
        sid = f"support-{i}"
        state["sources"][sid] = SourceReference(source_id=sid, source_type="market",
                                               title=sid, published_at=datetime(2026, 12, 21))
        ids.append(sid)
    node = state["assessments"][0]
    node.evidence_ids = node.claim_evidence[0].evidence_ids = ids
    calls = []
    def invoke(client, request, **kwargs):
        req = json.loads(request["messages"][1]["content"])
        calls.append(req)
        first = req["upstream_claims"][0]
        assert first["evidence_group"] == "G1"
        finding = dict(claim="需要检查", relation="rebut", target_claim_ids=["C2"],
                       upstream_claim_ids=["C1"], evidence_ids=[])
        if mode == "partial":
            finding["evidence_ids"] = first["evidence_ids"][:-missing]
        else:
            finding["evidence_groups"] = ["G2" if mode == "unrelated" else "G1"]
        if mode == "direct_unknown":
            finding["evidence_ids"] = ["S9999"]
        return json.dumps(dict(summary="待复核", findings=[finding], confidence=.5)), "stop"
    monkeypatch.setattr(llm, "_invoke_chat_completion", invoke)
    result = llm.request_llm_assessment(client=None, model="offline", state=state,
        agent_name="bear_researcher", stance="risk", debate_stage="rebuttal", debate_round=2)
    if mode == "explicit":
        assert len(calls) == 1 and result.outcome == "ok"
        assert set(result.claim_evidence[0].evidence_ids) == set(ids)
    else:
        assert len(calls) == 2 and result.outcome == "invalid_output"
        assert result.validation_code == {"partial": "missing_required_source",
            "unrelated": "unknown_claim_alias", "direct_unknown": "unknown_source_alias"}[mode]


def test_incomplete_moderation_uses_no_paid_manager(monkeypatch):
    from finscope.agents import llm_nodes as llm
    state = _round_state()
    state["assessments"][-1].outcome = "invalid_output"
    state.update(_moderate(state))
    monkeypatch.setattr(llm, "_invoke_chat_completion", lambda *a, **k: pytest.fail("paid adjudication"))
    summary, manager, verdict, exec_brief = llm.request_llm_synthesis_full(
        client=None, model="offline", state=state, max_tokens=512)
    assert "未完成" in summary and manager.outcome == "abstained"
    assert not verdict.debate_complete and not verdict.issues and exec_brief is None
