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
