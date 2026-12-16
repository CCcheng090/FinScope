"""Pure, auditable bridge from deterministic scorecards to LLM research input.

This module deliberately performs no provider, model, or write operation.  It
turns a persisted scorecard into one derived source plus the scorecard's still
resolvable raw sources, so later workflow and persistence layers can retain a
stable scorecard identity.
"""

from __future__ import annotations

from dataclasses import dataclass

from finscope.models import EventType, SourceReference, StockEvent
from finscope.research import ResearchScorecard
from finscope.research.contracts import ScorecardResearchBoundary
from finscope.storage import SQLiteRepository
from finscope.services.technical_research_facts import TechnicalResearchEvidence
from finscope.services.fundamental_research_facts import FundamentalResearchEvidence
from finscope.services.news_research_facts import NewsResearchEvidence


@dataclass(frozen=True)
class ScorecardResearchContext:
    """Read-only research input linked to one immutable scorecard snapshot."""

    scorecard_id: str
    scorecard_snapshot: str
    scorecard_source: SourceReference
    event: StockEvent
    sources: tuple[SourceReference, ...]
    resolved_source_ids: tuple[str, ...]
    unresolved_source_ids: tuple[str, ...]
    data_gaps: tuple[str, ...]
    supplemental_source_ids_by_agent: dict[str, tuple[str, ...]]

    def boundary(self) -> ScorecardResearchBoundary:
        """Build the immutable LLM boundary without changing stored facts."""

        return ScorecardResearchBoundary.create(
            scorecard=ResearchScorecard.model_validate_json(self.scorecard_snapshot),
            scorecard_id=self.scorecard_id,
            resolved_source_ids=self.resolved_source_ids,
            unresolved_source_ids=self.unresolved_source_ids,
            supplemental_source_ids_by_agent=self.supplemental_source_ids_by_agent,
            data_gaps=self.data_gaps,
        )


def _scorecard_id(scorecard: ResearchScorecard) -> str:
    return (
        f"scorecard-{scorecard.ts_code}-{scorecard.as_of:%Y%m%d%H%M%S}-"
        f"{scorecard.style.value}"
    )


def _source_ids_from_details(details: dict[str, object]) -> tuple[str, ...]:
    raw_source_ids = details.get("source_ids", ())
    if isinstance(raw_source_ids, str):
        return (raw_source_ids,)
    if isinstance(raw_source_ids, (tuple, list)):
        return tuple(str(item) for item in raw_source_ids if str(item))
    return ()


def _render_source_ids(
    source_ids: tuple[str, ...], *, unresolved_source_ids: set[str], empty_label: str = "无"
) -> str:
    if not source_ids:
        return empty_label
    return "、".join(
        f"{source_id}（上下文不可解析，非可用证据）"
        if source_id in unresolved_source_ids else source_id
        for source_id in source_ids
    )


def _scorecard_causal_source_ids(scorecard: ResearchScorecard) -> tuple[str, ...]:
    source_ids = list(scorecard.source_ids)
    for details in scorecard.factor_details.values():
        source_ids.extend(_source_ids_from_details(details))
    source_ids.extend(scorecard.risk_penalty_source_ids)
    source_ids.extend(flag.source_id for flag in scorecard.hard_risk_flags)
    return tuple(dict.fromkeys(source_ids))


def _factor_summary(
    scorecard: ResearchScorecard, *, unresolved_source_ids: set[str]
) -> str:
    parts: list[str] = []
    base_order = ("fundamental", "valuation", "technical", "event")
    extra_order = tuple(
        name for name in scorecard.factor_details
        if name not in base_order
    )
    for name in (*base_order, *extra_order):
        status = scorecard.factor_statuses.get(name)
        status_text = getattr(status, "value", status) or "not_covered"
        score = scorecard.factor_scores.get(name)
        score_text = f"{score:g}" if score is not None else "未覆盖"
        details = scorecard.factor_details.get(name, {})
        source_ids = _source_ids_from_details(details)
        sources_text = _render_source_ids(
            source_ids, unresolved_source_ids=unresolved_source_ids, empty_label="未覆盖"
        )
        weight = details.get("weight")
        contribution = details.get("contribution")
        weight_text = f"{float(weight):g}" if isinstance(weight, (int, float)) else "未记录"
        contribution_text = (
            f"{float(contribution):g}"
            if isinstance(contribution, (int, float)) else "未记录"
        )
        parts.append(
            f"{name}：状态 {status_text}，分数 {score_text}，来源 {sources_text}，"
            f"权重 {weight_text}，贡献 {contribution_text}"
        )
    return "；".join(parts)


def _derived_scorecard_source(
    scorecard: ResearchScorecard, *, data_gaps: tuple[str, ...], unresolved_source_ids: tuple[str, ...]
) -> SourceReference:
    source_id = (
        f"derived-scorecard-{scorecard.ts_code}-{scorecard.as_of:%Y%m%d%H%M%S}-"
        f"{scorecard.style.value}"
    )
    hard_risk = (
        "已触发已验证硬风险熔断"
        if scorecard.hard_risk_triggered
        else "未触发已验证硬风险熔断；这不代表未覆盖风险不存在"
    )
    unresolved = set(unresolved_source_ids)
    risk_gaps = "；".join(scorecard.risk_not_covered) or "无额外风险核查缺口记录"
    penalty_sources = _render_source_ids(
        scorecard.risk_penalty_source_ids, unresolved_source_ids=unresolved
    )
    hard_flag_text = (
        "；".join(
            f"{flag.label}（{flag.code}，来源 "
            f"{_render_source_ids((flag.source_id,), unresolved_source_ids=unresolved)}）"
            for flag in scorecard.hard_risk_flags
        )
        or "无已验证硬风险标志"
    )
    return SourceReference(
        source_id=source_id,
        source_type="financial",
        title=f"确定性关注评分 {scorecard.ts_code} · {scorecard.as_of:%Y-%m-%d}",
        published_at=scorecard.as_of,
        excerpt=(
            f"关注分 {scorecard.score:g}，基础分 {scorecard.base_score:g}，"
            f"评级 {scorecard.rating.value}，数据覆盖率 {scorecard.coverage_rate:.0%}。"
            f"评分风格 {scorecard.style.value}，行业模板 {scorecard.industry_kind.value}，"
            f"可生成深度研究简报：{'是' if scorecard.deep_research_eligible else '否'}。"
            f"因子：{_factor_summary(scorecard, unresolved_source_ids=unresolved)}。"
            f"软风险扣分 {scorecard.risk_penalty:g}，扣分来源 {penalty_sources}。"
            f"硬风险状态：{hard_risk}。硬风险标志：{hard_flag_text}。"
            f"数据缺口：{'；'.join(data_gaps) or '无'}。"
            f"风险核查未覆盖：{risk_gaps}。"
            f"评分策略：{scorecard.policy_version}。"
        ),
    )


def _resolve_sources(
    repository: SQLiteRepository, source_ids: tuple[str, ...]
) -> tuple[tuple[SourceReference, ...], tuple[str, ...], tuple[str, ...]]:
    """Resolve each ID independently: a missing source cannot erase known facts."""

    resolved: list[SourceReference] = []
    resolved_ids: list[str] = []
    unresolved_ids: list[str] = []
    seen: set[str] = set()
    for source_id in source_ids:
        if source_id in seen:
            continue
        seen.add(source_id)
        try:
            found = repository.get_sources([source_id])
        except KeyError:
            unresolved_ids.append(source_id)
            continue
        if found:
            resolved.append(found[0])
            resolved_ids.append(source_id)
        else:
            unresolved_ids.append(source_id)
    return tuple(resolved), tuple(resolved_ids), tuple(unresolved_ids)


def _deduplicate_frozen_sources(sources: tuple[SourceReference, ...]) -> tuple[SourceReference, ...]:
    """Keep one source body per ID; an alias may never replace frozen facts."""

    by_id: dict[str, SourceReference] = {}
    for source in sources:
        existing = by_id.get(source.source_id)
        if existing is None:
            by_id[source.source_id] = source
            continue
        if existing.model_dump(mode="json") != source.model_dump(mode="json"):
            raise ValueError(f"冻结研究来源 ID 冲突：{source.source_id}")
    return tuple(by_id.values())


def build_scorecard_research_context(
    repository: SQLiteRepository,
    scorecard: ResearchScorecard,
    display_name: str,
    *,
    technical_evidence: TechnicalResearchEvidence | None = None,
    fundamental_evidence: FundamentalResearchEvidence | None = None,
    news_evidence: NewsResearchEvidence | None = None,
) -> ScorecardResearchContext:
    """Build a source-auditable LLM input without mutating ``repository``.

    Missing historical source IDs are disclosed as data gaps and never replaced
    by synthetic lookalikes.  The only synthetic source is the deterministic
    scorecard summary itself.
    """

    resolved, resolved_ids, unresolved_ids = _resolve_sources(
        repository, _scorecard_causal_source_ids(scorecard)
    )
    evidence_packets = tuple(
        packet for packet in (technical_evidence, fundamental_evidence, news_evidence)
        if packet is not None
    )
    supplemental_sources = tuple(
        source for packet in evidence_packets for source in packet.sources
    )
    supplemental_ids = tuple(source.source_id for source in supplemental_sources)
    all_resolved_ids = tuple(dict.fromkeys((*resolved_ids, *supplemental_ids)))
    data_gaps = list(scorecard.data_gaps)
    for packet in evidence_packets:
        # Technical evidence exposes a legacy ``all_data_gaps`` property;
        # cache-only packets expose their frozen ``data_gaps`` directly.
        data_gaps.extend(getattr(packet, "all_data_gaps", packet.data_gaps))
    data_gaps.extend(
        f"研究上下文未找到评分卡来源：{source_id}"
        for source_id in unresolved_ids
    )
    scorecard_source = _derived_scorecard_source(
        scorecard, data_gaps=tuple(dict.fromkeys(data_gaps)),
        unresolved_source_ids=unresolved_ids,
    )
    boundary = ScorecardResearchBoundary.create(
        scorecard=scorecard, scorecard_id=_scorecard_id(scorecard),
        resolved_source_ids=all_resolved_ids, unresolved_source_ids=unresolved_ids,
        supplemental_source_ids_by_agent={
            agent: tuple(dict.fromkeys(
                source_id
                for packet in evidence_packets
                for source_id in packet.supplemental_source_ids_by_agent.get(agent, ())
            ))
            for agent in {
                agent_name
                for packet in evidence_packets
                for agent_name in packet.supplemental_source_ids_by_agent
            }
        } or None,
        data_gaps=tuple(dict.fromkeys(data_gaps)),
    )
    source_ids = list(boundary.expected_event_source_ids())
    frozen_sources = _deduplicate_frozen_sources(
        (scorecard_source, *resolved, *supplemental_sources)
    )
    event = StockEvent(
        event_id=(
            f"scorecard-{scorecard.ts_code}-{scorecard.as_of:%Y%m%d%H%M%S}-"
            f"{scorecard.style.value}"
        ),
        ts_code=scorecard.ts_code,
        name=display_name or scorecard.ts_code,
        event_type=EventType.SCORECARD_RESEARCH,
        occurred_at=scorecard.as_of,
        trigger_reason=(
            f"确定性关注评分 {scorecard.score:g} · {scorecard.rating.value}"
        ),
        trigger_value=scorecard.score,
        source_ids=source_ids,
        metadata={
            "scorecard_id": _scorecard_id(scorecard),
            "scorecard_fingerprint": boundary.fingerprint,
            "scorecard_source_id": scorecard_source.source_id,
            "coverage_rate": scorecard.coverage_rate,
            "hard_risk_triggered": scorecard.hard_risk_triggered,
            "risk_not_covered_count": len(scorecard.risk_not_covered),
            "policy_version": scorecard.policy_version,
            "technical_snapshot_json": (
                technical_evidence.archival_snapshot_json if technical_evidence else None
            ),
            "fundamental_snapshot_json": (
                fundamental_evidence.archival_snapshot_json if fundamental_evidence else None
            ),
            "news_snapshot_json": (
                news_evidence.archival_snapshot_json if news_evidence else None
            ),
        },
    )
    return ScorecardResearchContext(
        scorecard_id=_scorecard_id(scorecard),
        scorecard_snapshot=scorecard.model_dump_json(),
        scorecard_source=scorecard_source,
        event=event,
        sources=frozen_sources,
        resolved_source_ids=all_resolved_ids,
        unresolved_source_ids=unresolved_ids,
        data_gaps=tuple(dict.fromkeys(data_gaps)),
        supplemental_source_ids_by_agent={
            agent: tuple(dict.fromkeys(
                source_id
                for packet in evidence_packets
                for source_id in packet.supplemental_source_ids_by_agent.get(agent, ())
            ))
            for agent in {
                agent_name
                for packet in evidence_packets
                for agent_name in packet.supplemental_source_ids_by_agent
            }
        },
    )
