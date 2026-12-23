"""Offline deterministic nodes matching the future LangGraph call contract."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Mapping

from finscope.graph.state import NodeUpdate, WorkflowState
from finscope.graph.validation import (
    claim_lineage_violations,
    guarded_brief,
    verdict_from_state,
    invalid_claim_lineage_claim_ids,
)
from finscope.models import ClaimEvidence, AgentAssessment, EventType, ResearchBrief, RiskLevel


EVENT_LABELS = {
    EventType.PRICE_ANOMALY: "价格异动",
    EventType.VOLUME_ANOMALY: "成交量异动",
    EventType.TREND_CHANGE: "趋势变化",
    EventType.FINANCIAL_CHANGE: "财务变化",
    EventType.ANNOUNCEMENT: "公司公告",
    EventType.NEWS: "新闻事件",
    EventType.SCORECARD_RESEARCH: "评分卡研究请求",
}

RISK_MESSAGES = {
    EventType.PRICE_ANOMALY: "价格异动可能由短期交易行为驱动，不能单独证明基本面变化",
    EventType.VOLUME_ANOMALY: "成交量放大仅表示关注度变化，方向和持续性仍需验证",
    EventType.TREND_CHANGE: "均线交叉是历史价格计算结果，不能单独证明未来趋势会延续",
    EventType.FINANCIAL_CHANGE: "单期财务变化可能受非经常性因素影响，需要结合后续披露核验",
    EventType.ANNOUNCEMENT: "公告描述的计划或预期未必已经实施，实际影响仍有不确定性",
    EventType.NEWS: "新闻可能存在时效、转述或信息不完整问题，应优先核对原始来源",
    EventType.SCORECARD_RESEARCH: "评分卡是确定性研究入口，不是财务变化或无风险声明；未覆盖风险和数据缺口仍需人工核验",
}

SEVERE_KEYWORDS = ("退市", "立案", "重大违法", "暴雷", "资不抵债")
HIGH_RISK_KEYWORDS = ("减持", "处罚", "诉讼", "亏损", "下滑", "违约", "异常")


def _source_ids(state: WorkflowState) -> list[str]:
    """Return only event references present in the source registry."""

    return [source_id for source_id in state["event"].source_ids if source_id in state["sources"]]


def _claim_evidence(claim: str, source_ids: list[str]) -> list[ClaimEvidence]:
    """Build the claim-level contract while retaining legacy aggregate IDs."""

    return [ClaimEvidence(claim=claim, evidence_ids=source_ids)]


def _risk_level(state: WorkflowState) -> RiskLevel:
    boundary = state.get("boundary")
    if boundary is not None:
        card = boundary.scorecard
        if card.hard_risk_triggered:
            return RiskLevel.CRITICAL
        rating_val = getattr(card.rating, "value", str(card.rating))
        if (
            card.risk_penalty >= 10.0
            or card.coverage_rate < 0.6
            or rating_val in {"bear", "strong_bear", "cautious_avoid"}
        ):
            return RiskLevel.HIGH
        if (
            card.risk_penalty > 0
            or bool(card.risk_not_covered)
            or bool(boundary.data_gaps)
            or bool(boundary.unresolved_source_ids)
        ):
            return RiskLevel.MEDIUM
        return RiskLevel.LOW
    text = " ".join(
        [
            state["event"].trigger_reason,
            *(source.excerpt for source in state["sources"].values()),
        ]
    )
    if any(keyword in text for keyword in SEVERE_KEYWORDS):
        return RiskLevel.CRITICAL
    if any(keyword in text for keyword in HIGH_RISK_KEYWORDS):
        return RiskLevel.HIGH
    if state["event"].event_type in {
        EventType.FINANCIAL_CHANGE,
        EventType.ANNOUNCEMENT,
        EventType.NEWS,
        EventType.PRICE_ANOMALY,
        EventType.VOLUME_ANOMALY,
        EventType.TREND_CHANGE,
        EventType.SCORECARD_RESEARCH,
    }:
        return RiskLevel.MEDIUM
    return RiskLevel.LOW


def event_analysis_node(state: WorkflowState) -> NodeUpdate:
    """Extract the deterministic event fact already identified upstream."""

    event = state["event"]
    label = EVENT_LABELS[event.event_type]
    claim = f"规则触发原因为：{event.trigger_reason}"
    source_ids = _source_ids(state)
    assessment = AgentAssessment(
        agent_name="event_analysis",
        stance="neutral",
        summary=f"{event.name}触发{label}监控规则。",
        claims=[claim],
        claim_evidence=_claim_evidence(claim, source_ids),
        evidence_ids=source_ids,
        uncertainties=["该节点仅确认事件事实，不判断未来价格方向。"],
        confidence=0.9,
    )
    return {"assessments": [assessment]}


def supporting_case_node(state: WorkflowState) -> NodeUpdate:
    """Explain why the detected event deserves research attention."""

    event = state["event"]
    claim = f"{event.name}已由确定性规则识别为{EVENT_LABELS[event.event_type]}。"
    source_ids = _source_ids(state)
    assessment = AgentAssessment(
        agent_name="supporting_case",
        stance="support",
        summary="该事件已达到预设监控条件，值得进入研究队列。",
        claims=[claim],
        claim_evidence=_claim_evidence(claim, source_ids),
        evidence_ids=source_ids,
        uncertainties=["值得关注不等于支持买入或预测上涨。"],
        confidence=0.78,
    )
    return {"assessments": [assessment]}


def risk_challenge_node(state: WorkflowState) -> NodeUpdate:
    """Add a counterargument and explicitly constrain interpretation."""

    event = state["event"]
    claim = "现有材料只支持事件已发生或被报道，不支持确定性的价格预测。"
    source_ids = _source_ids(state)
    assessment = AgentAssessment(
        agent_name="risk_challenge",
        stance="risk",
        summary=RISK_MESSAGES[event.event_type],
        claims=[claim],
        claim_evidence=_claim_evidence(claim, source_ids),
        evidence_ids=source_ids,
        uncertainties=["后续披露、市场环境和信息真实性可能改变当前判断。"],
        confidence=0.74,
    )
    return {"assessments": [assessment], "risk_level": _risk_level(state)}


def risk_level_node(state: WorkflowState) -> NodeUpdate:
    """Set risk deterministically without adding another opinion assessment."""

    return {"risk_level": _risk_level(state)}


def evidence_audit_node(state: WorkflowState) -> NodeUpdate:
    """Measure individual-claim coverage and report unsupported statements."""

    known_ids = set(state["sources"])
    total_claims = 0
    covered_claims = 0
    invalid_ids: set[str] = set()
    unsupported_claims: list[str] = []
    valid_evidence_ids: set[str] = set()
    lineage_violations = claim_lineage_violations(state["assessments"])
    invalid_lineage_claim_ids = invalid_claim_lineage_claim_ids(state["assessments"])
    research_claim_ids = {
        item.claim_id
        for assessment in state["assessments"]
        if assessment.agent_name in {
            "technical_analyst", "fundamental_analyst", "news_event_analyst",
            "bull_researcher", "bear_researcher",
        }
        for item in assessment.claim_evidence
        if item.claim_id is not None
    }
    identified_lineage_mode = any(
        item.claim_id is not None
        for assessment in state["assessments"]
        if assessment.agent_name in {
            "technical_analyst", "fundamental_analyst", "news_event_analyst",
            "bull_researcher", "bear_researcher",
        }
        for item in assessment.claim_evidence
    )

    for assessment in state["assessments"]:
        mapped_evidence: dict[str, deque[ClaimEvidence]] = defaultdict(deque)
        for item in assessment.claim_evidence:
            mapped_evidence[item.claim].append(item)
        for claim in assessment.claims:
            total_claims += 1
            # Legacy assessments have only aggregate evidence IDs.  New
            # assessments provide an explicit mapping for each statement.
            item = mapped_evidence[claim].popleft() if mapped_evidence[claim] else None
            evidence_ids = item.evidence_ids if item is not None else (
                [] if assessment.claim_evidence else assessment.evidence_ids
            )
            valid_ids = set(evidence_ids) & known_ids
            invalid_ids.update(set(evidence_ids) - known_ids)
            valid_evidence_ids.update(valid_ids)
            legacy_manager_without_lineage = (
                item is not None
                and item.claim_id is None
                and assessment.agent_name in {"llm_synthesizer", "research_manager"}
                and (
                    bool(set(item.upstream_claim_ids) - research_claim_ids)
                    or (identified_lineage_mode and not item.upstream_claim_ids)
                    or bool(set(item.upstream_claim_ids) & invalid_lineage_claim_ids)
                )
            )
            invalid_lineage_claim = (
                item is not None
                and item.claim_id is not None
                and item.claim_id in invalid_lineage_claim_ids
            ) or legacy_manager_without_lineage
            if valid_ids and not invalid_ids.intersection(evidence_ids) and not invalid_lineage_claim:
                covered_claims += 1
            else:
                unsupported_claims.append(f"{assessment.agent_name}：{claim}")

    completeness = covered_claims / total_claims if total_claims else 1.0
    if lineage_violations:
        summary = (
            "审查发现结论血缘不可信；不可信主张未计入证据覆盖。"
            f"另有{len(unsupported_claims)}条未覆盖主张和{len(invalid_ids)}个无效来源引用。"
        )
        uncertainties = [
            *(f"血缘不可信：{violation}" for violation in lineage_violations),
            *(f"未覆盖主张：{claim}" for claim in unsupported_claims),
            *(f"无效来源：{source_id}" for source_id in sorted(invalid_ids)),
        ]
    elif invalid_ids or unsupported_claims:
        summary = (
            f"审查到{len(unsupported_claims)}条无来源主张，"
            f"以及{len(invalid_ids)}个无效来源引用。"
        )
        uncertainties = [
            *(f"无来源主张：{claim}" for claim in unsupported_claims),
            *(f"无效来源：{source_id}" for source_id in sorted(invalid_ids)),
        ]
    else:
        summary = "证据引用均可追溯到本次工作流的来源记录。"
        uncertainties = []

    audit_claim = f"审查前观点的证据覆盖率为{completeness:.0%}。"
    audit_evidence_ids = sorted(valid_evidence_ids)

    audit = AgentAssessment(
        agent_name="evidence_audit",
        stance="audit",
        summary=summary,
        claims=[audit_claim],
        claim_evidence=_claim_evidence(audit_claim, audit_evidence_ids),
        evidence_ids=audit_evidence_ids,
        uncertainties=uncertainties,
        confidence=1.0,
    )
    return {
        "assessments": [audit],
        "evidence_completeness": completeness,
    }


def research_brief_node(state: WorkflowState) -> NodeUpdate:
    """Build the final domain object from previously audited state."""

    risk_level = state.get("risk_level", _risk_level(state))
    action = {
        RiskLevel.CRITICAL: "review",
        RiskLevel.HIGH: "review",
        RiskLevel.MEDIUM: "monitor",
        RiskLevel.LOW: "ignore",
    }[risk_level]
    event = state["event"]
    brief = ResearchBrief(
        brief_id=f"brief-{event.event_id}",
        event=event,
        assessments=state["assessments"],
        final_summary=state.get("final_summary") or (
            f"{event.name}触发{EVENT_LABELS[event.event_type]}监控。"
            "现有证据支持将其纳入研究流程，但不支持确定性的价格判断。"
        ),
        risk_level=risk_level,
        evidence_completeness=state.get("evidence_completeness", 0.0),
        action=action,
        executive_brief=state.get("executive_brief"),
        debate_verdict=verdict_from_state(state),
    )
    return {"brief": guarded_brief(brief, sources=state.get("sources"))}
