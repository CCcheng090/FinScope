"""Evidence-chain validation shared by offline and LangGraph workflows."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from finscope.models import (
    AgentAssessment, DebateVerdict, EventType, ResearchBrief, SourceReference, StockEvent,
)
from finscope.research.contracts import ScorecardResearchBoundary


DOMAIN_AGENT_NAMES = frozenset({
    "technical_analyst",
    "fundamental_analyst",
    "news_event_analyst",
})
LINEAGE_AGENT_NAMES = DOMAIN_AGENT_NAMES | {"bull_researcher", "bear_researcher"}
MANAGER_AGENT_NAMES = frozenset({"llm_synthesizer", "research_manager"})


def claim_lineage_violations(assessments: list[AgentAssessment]) -> list[str]:
    """Return global lineage violations for identified LLM research claims.

    Older stored briefs predate claim IDs.  They remain readable when every
    relevant claim is legacy; once any domain or debate claim has an ID, the
    entire domain/debate chain must use the identified contract.
    """

    lineage_assessments = [
        assessment
        for assessment in assessments
        if assessment.agent_name in LINEAGE_AGENT_NAMES and assessment.claims
    ]
    relevant_items = [
        item
        for assessment in lineage_assessments
        for item in assessment.claim_evidence
    ]
    identified_items = [item for item in relevant_items if item.claim_id is not None]
    violations: list[str] = []
    all_identified = [
        (assessment.agent_name, item)
        for assessment in assessments
        for item in assessment.claim_evidence
        if item.claim_id is not None
    ]
    claim_agent = {item.claim_id: agent_name for agent_name, item in all_identified}
    claim_round = {
        item.claim_id: (item.debate_round if item.debate_round is not None else assessment.debate_round)
        for assessment in assessments
        for item in assessment.claim_evidence
        if item.claim_id is not None
    }
    claim_item_map = {item.claim_id: item for _, item in all_identified}
    upstream_ids = {
        ref_id
        for assessment in assessments
        for item in assessment.claim_evidence
        for ref_id in (*item.upstream_claim_ids, *item.target_claim_ids)
    }
    unknown_ids = sorted(upstream_ids - set(claim_agent))
    unknown_violation = (
        f"unknown upstream claim id: {', '.join(unknown_ids)}"
        if unknown_ids else None
    )

    # Legacy briefs have no graph to validate.  They remain compatible only
    # when they also contain no unresolved lineage references.
    if not all_identified:
        if unknown_violation is not None:
            violations.append(unknown_violation)
        return violations

    if len(identified_items) != len(relevant_items):
        violations.append("claim lineage contains mixed legacy and identified claims")

    for assessment in lineage_assessments:
        if Counter(assessment.claims) != Counter(
            item.claim for item in assessment.claim_evidence
        ):
            violations.append(
                f"{assessment.agent_name} claims require exactly one claim_evidence mapping"
            )
        if any(item.claim_id is None for item in assessment.claim_evidence):
            violations.append(
                f"{assessment.agent_name} claim_evidence is missing a claim id"
            )

    claim_ids = [item.claim_id for _, item in all_identified]
    duplicate_ids = sorted(
        claim_id
        for claim_id, count in Counter(claim_ids).items()
        if count > 1
    )
    if duplicate_ids:
        violations.append(f"duplicate claim id: {', '.join(duplicate_ids)}")
    if unknown_violation is not None:
        violations.append(unknown_violation)

    graph = {
        item.claim_id: [
            ref_id
            for ref_id in dict.fromkeys((*item.upstream_claim_ids, *item.target_claim_ids))
            if ref_id in claim_agent
        ]
        for _, item in all_identified
    }
    visiting: set[str] = set()
    visited: set[str] = set()

    def contains_cycle(claim_id: str) -> bool:
        if claim_id in visiting:
            return True
        if claim_id in visited:
            return False
        visiting.add(claim_id)
        if any(contains_cycle(upstream_id) for upstream_id in graph.get(claim_id, [])):
            return True
        visiting.remove(claim_id)
        visited.add(claim_id)
        return False

    if any(contains_cycle(claim_id) for claim_id in graph if claim_id not in visited):
        violations.append("claim lineage contains a cycle")

    def domain_ancestors(claim_id: str, seen: set[str] | None = None) -> set[str]:
        seen = seen or set()
        if claim_id in seen:
            return set()
        item = next(
            (candidate for _, candidate in all_identified if candidate.claim_id == claim_id),
            None,
        )
        if item is None:
            return set()
        ancestors: set[str] = set()
        for upstream_id in item.upstream_claim_ids:
            if claim_agent.get(upstream_id) in DOMAIN_AGENT_NAMES:
                ancestors.add(upstream_id)
            ancestors.update(domain_ancestors(upstream_id, {*seen, claim_id}))
        return ancestors

    for assessment in lineage_assessments:
        for item in assessment.claim_evidence:
            effective_round = item.debate_round if item.debate_round is not None else assessment.debate_round
            upstream_agents = {
                claim_agent.get(upstream_id) for upstream_id in item.upstream_claim_ids
            }
            has_domain = bool(upstream_agents & DOMAIN_AGENT_NAMES)

            if effective_round is not None and assessment.agent_name in {"bull_researcher", "bear_researcher"}:
                # Adversarial v3 debate lineage contract
                required_domain_evidence = {
                    evidence_id
                    for upstream_id in item.upstream_claim_ids
                    if claim_agent.get(upstream_id) in DOMAIN_AGENT_NAMES
                    and upstream_id in claim_item_map
                    for evidence_id in claim_item_map[upstream_id].evidence_ids
                }
                if required_domain_evidence and not required_domain_evidence.issubset(item.evidence_ids):
                    violations.append(
                        f"{assessment.agent_name} evidence must include upstream domain evidence"
                    )
                if effective_round == 1:
                    if not has_domain:
                        violations.append(
                            f"{assessment.agent_name} opening finding must cite a domain upstream claim"
                        )
                else:
                    opponent = "bear_researcher" if assessment.agent_name == "bull_researcher" else "bull_researcher"
                    valid_targets = [
                        tid for tid in item.target_claim_ids
                        if claim_agent.get(tid) == opponent
                        and (claim_round.get(tid) or 0) < effective_round
                    ]
                    if not valid_targets:
                        violations.append(
                            f"{assessment.agent_name} rebuttal must target an earlier-round {opponent} claim"
                        )
                    invalid_targets = [
                        tid for tid in item.target_claim_ids
                        if claim_agent.get(tid) != opponent
                        or (claim_round.get(tid) or 0) >= effective_round
                    ]
                    if invalid_targets:
                        violations.append(
                            f"{assessment.agent_name} target_claim_ids must only reference earlier-round {opponent} claims"
                        )
                continue

            # Legacy v2 single-pass Bull -> Bear contract
            if assessment.agent_name == "bull_researcher" and not has_domain:
                violations.append("Bull finding must cite a domain upstream claim")
            if assessment.agent_name == "bear_researcher" and (
                not has_domain or "bull_researcher" not in upstream_agents
            ):
                violations.append(
                    "Bear finding must cite both Bull and domain upstream claims"
                )
            if assessment.agent_name == "bull_researcher":
                required_evidence = {
                    evidence_id
                    for upstream_id in item.upstream_claim_ids
                    for agent_name, upstream_item in all_identified
                    if upstream_item.claim_id == upstream_id
                    and agent_name in DOMAIN_AGENT_NAMES
                    for evidence_id in upstream_item.evidence_ids
                }
                if not required_evidence.issubset(item.evidence_ids):
                    violations.append(
                        "Bull evidence must include upstream domain evidence"
                    )
            if assessment.agent_name == "bear_researcher":
                bull_ids = {
                    upstream_id
                    for upstream_id in item.upstream_claim_ids
                    if claim_agent.get(upstream_id) == "bull_researcher"
                }
                cited_domains = {
                    upstream_id
                    for upstream_id in item.upstream_claim_ids
                    if claim_agent.get(upstream_id) in DOMAIN_AGENT_NAMES
                }
                bull_domain_ancestors = set().union(
                    *(domain_ancestors(bull_id) for bull_id in bull_ids)
                ) if bull_ids else set()
                if cited_domains - bull_domain_ancestors:
                    violations.append(
                        "Bear domain upstream must be an ancestor of its Bull claim"
                    )
    for assessment in assessments:
        if assessment.agent_name not in MANAGER_AGENT_NAMES:
            continue
        for item in assessment.claim_evidence:
            if item.claim and not item.upstream_claim_ids:
                violations.append("Manager finding must cite an upstream claim")
            if any(
                claim_agent.get(upstream_id) not in LINEAGE_AGENT_NAMES
                for upstream_id in item.upstream_claim_ids
            ):
                violations.append(
                    "Manager upstream must reference a research chain claim"
                )
    return list(dict.fromkeys(violations))


def invalid_claim_lineage_claim_ids(assessments: list[AgentAssessment]) -> set[str]:
    """Return invalid identified claim IDs, including dependent conclusions."""

    if not claim_lineage_violations(assessments):
        return set()

    entries = [
        (assessment.agent_name, item)
        for assessment in assessments
        for item in assessment.claim_evidence
    ]
    identified_entries = [
        (agent_name, item)
        for agent_name, item in entries
        if item.claim_id is not None
    ]
    claim_agent = {item.claim_id: agent_name for agent_name, item in identified_entries}
    claim_item = {item.claim_id: item for _, item in identified_entries}
    claim_round = {
        item.claim_id: (item.debate_round if item.debate_round is not None else assessment.debate_round)
        for assessment in assessments
        for item in assessment.claim_evidence
        if item.claim_id is not None
    }
    known_ids = set(claim_agent)
    invalid_ids: set[str] = set()

    duplicate_ids = {
        claim_id
        for claim_id, count in Counter(
            item.claim_id for _, item in identified_entries
        ).items()
        if count > 1
    }
    for agent_name, item in entries:
        if (set(item.upstream_claim_ids) | set(item.target_claim_ids)) - known_ids:
            if item.claim_id is not None:
                invalid_ids.add(item.claim_id)
        if item.claim_id in duplicate_ids:
            if item.claim_id is not None:
                invalid_ids.add(item.claim_id)

    relevant_entries = [
        (agent_name, item)
        for agent_name, item in entries
        if agent_name in LINEAGE_AGENT_NAMES
    ]
    identified_lineage_mode = any(
        item.claim_id is not None for _, item in relevant_entries
    )
    relevant_ids = [item.claim_id for _, item in relevant_entries]
    if any(claim_id is None for claim_id in relevant_ids) and any(
        claim_id is not None for claim_id in relevant_ids
    ):
        invalid_ids.update(
            item.claim_id for _, item in relevant_entries if item.claim_id is not None
        )

    def domain_ancestor_ids(claim_id: str, seen: set[str] | None = None) -> set[str]:
        seen = seen or set()
        if claim_id in seen or claim_id not in claim_item:
            return set()
        ancestors: set[str] = set()
        for upstream_id in claim_item[claim_id].upstream_claim_ids:
            if claim_agent.get(upstream_id) in DOMAIN_AGENT_NAMES:
                ancestors.add(upstream_id)
            ancestors.update(domain_ancestor_ids(upstream_id, {*seen, claim_id}))
        return ancestors

    for assessment in assessments:
        if assessment.agent_name in MANAGER_AGENT_NAMES:
            for item in assessment.claim_evidence:
                manager_invalid = not item.upstream_claim_ids or any(
                    claim_agent.get(upstream_id) not in LINEAGE_AGENT_NAMES
                    for upstream_id in item.upstream_claim_ids
                )
                if manager_invalid and item.claim_id is not None:
                    invalid_ids.add(item.claim_id)
            continue
        if assessment.agent_name not in LINEAGE_AGENT_NAMES:
            continue
        mapped_claims = Counter(item.claim for item in assessment.claim_evidence)
        declared_claims = Counter(assessment.claims)
        if mapped_claims != declared_claims:
            invalid_ids.update(
                item.claim_id
                for item in assessment.claim_evidence
                if item.claim_id is not None
            )
        for item in assessment.claim_evidence:
            if not identified_lineage_mode:
                continue
            effective_round = item.debate_round if item.debate_round is not None else assessment.debate_round
            upstream_agents = {
                claim_agent.get(upstream_id) for upstream_id in item.upstream_claim_ids
            }
            has_domain = bool(upstream_agents & DOMAIN_AGENT_NAMES)
            if effective_round is not None and assessment.agent_name in {"bull_researcher", "bear_researcher"}:
                required_evidence = {
                    evidence_id
                    for upstream_id in item.upstream_claim_ids
                    if claim_agent.get(upstream_id) in DOMAIN_AGENT_NAMES
                    and upstream_id in claim_item
                    for evidence_id in claim_item[upstream_id].evidence_ids
                }
                if required_evidence and not required_evidence.issubset(item.evidence_ids):
                    if item.claim_id is not None:
                        invalid_ids.add(item.claim_id)
                if effective_round == 1:
                    if not has_domain and item.claim_id is not None:
                        invalid_ids.add(item.claim_id)
                else:
                    opponent = "bear_researcher" if assessment.agent_name == "bull_researcher" else "bull_researcher"
                    valid_targets = [
                        tid for tid in item.target_claim_ids
                        if claim_agent.get(tid) == opponent
                        and (claim_round.get(tid) or 0) < effective_round
                    ]
                    invalid_targets = [
                        tid for tid in item.target_claim_ids
                        if claim_agent.get(tid) != opponent
                        or (claim_round.get(tid) or 0) >= effective_round
                    ]
                    if (not valid_targets or invalid_targets) and item.claim_id is not None:
                        invalid_ids.add(item.claim_id)
                continue

            role_invalid = (
                assessment.agent_name == "bull_researcher" and not has_domain
            ) or (
                assessment.agent_name == "bear_researcher"
                and (not has_domain or "bull_researcher" not in upstream_agents)
            )
            if role_invalid:
                if item.claim_id is not None:
                    invalid_ids.add(item.claim_id)
            if assessment.agent_name == "bull_researcher":
                required_evidence = {
                    evidence_id
                    for upstream_id in item.upstream_claim_ids
                    if claim_agent.get(upstream_id) in DOMAIN_AGENT_NAMES
                    for evidence_id in claim_item[upstream_id].evidence_ids
                }
                if not required_evidence.issubset(item.evidence_ids):
                    if item.claim_id is not None:
                        invalid_ids.add(item.claim_id)
            if assessment.agent_name == "bear_researcher":
                bull_ids = {
                    upstream_id
                    for upstream_id in item.upstream_claim_ids
                    if claim_agent.get(upstream_id) == "bull_researcher"
                }
                cited_domains = {
                    upstream_id
                    for upstream_id in item.upstream_claim_ids
                    if claim_agent.get(upstream_id) in DOMAIN_AGENT_NAMES
                }
                bull_domains = set().union(
                    *(domain_ancestor_ids(bull_id) for bull_id in bull_ids)
                ) if bull_ids else set()
                if cited_domains - bull_domains and item.claim_id is not None:
                    invalid_ids.add(item.claim_id)

    def depends_on_self(start_id: str, current_id: str, seen: set[str]) -> bool:
        for upstream_id in dict.fromkeys(
            (*claim_item[current_id].upstream_claim_ids, *claim_item[current_id].target_claim_ids)
        ):
            if upstream_id == start_id:
                return True
            if upstream_id in claim_item and upstream_id not in seen:
                if depends_on_self(start_id, upstream_id, {*seen, upstream_id}):
                    return True
        return False

    for claim_id in known_ids:
        if depends_on_self(claim_id, claim_id, {claim_id}):
            invalid_ids.add(claim_id)

    changed = True
    while changed:
        changed = False
        for agent_name, item in entries:
            if (set(item.upstream_claim_ids) | set(item.target_claim_ids)) & invalid_ids:
                if item.claim_id is not None and item.claim_id not in invalid_ids:
                    invalid_ids.add(item.claim_id)
                    changed = True

    return invalid_ids


DEBATERS = ("bull_researcher", "bear_researcher")
_FAILURES = ("missing_node", "invalid_output", "no_upstream", "abstained")


@dataclass(frozen=True)
class DebateIntegrity:
    is_adversarial: bool
    debate_complete: bool | None
    stop_detail: str | None
    affected_roles: list[str]
    last_complete_round: int
    valid_ids: dict[str, set[str]]
    bilateral: list[bool]

    @property
    def note(self) -> str | None:
        if self.debate_complete is False:
            side = {DEBATERS[0]: "多方", DEBATERS[1]: "空方"}
            who = "、".join(side[r] for r in self.affected_roles) or "双方"
            if not self.stop_detail:
                return "历史记录无法确认双边完整性，未完成双边辩论，本次不作多空比较。"
            retained = [side[r] + "观点" for r in DEBATERS if self.valid_ids[r]]
            materials = "领域分析" + ("和" + "、".join(retained) if retained else "")
            reason = {
                "invalid_output": "引用校验未通过", "missing_node": "缺少有效发言记录",
                "no_upstream": "缺少可用上游观点", "abstained": "未找到可核验的反证",
            }.get(self.stop_detail, "历史记录无法确认双边完整性")
            return (f"{who}第 {self.last_complete_round + 1} 轮{reason}，未完成双边辩论。"
                    f"已保留{materials}，本次不作多空比较。")
        if not all(self.bilateral):
            return "部分议题缺少有效双边引用，本次不作整体多空比较。"
        return None


def evaluate_debate_integrity(
    brief_or_assessments: ResearchBrief | list[AgentAssessment],
    debate_verdict: DebateVerdict | None = None, *, through_round: int | None = None,
    sources: Mapping[str, SourceReference] | None = None,
) -> DebateIntegrity:
    """Replay consecutive rounds without trusting persisted success flags."""
    if isinstance(brief_or_assessments, ResearchBrief):
        assessments = brief_or_assessments.assessments
        debate_verdict = brief_or_assessments.debate_verdict
    else:
        assessments = brief_or_assessments
    verdict = debate_verdict
    nodes = [a for a in assessments if a.agent_name in DEBATERS and a.debate_round]
    rounds = max([through_round or 0, verdict.rounds_completed if verdict else 0,
                  *(a.debate_round for a in nodes)])
    valid = {role: set() for role in DEBATERS}
    if not rounds:
        return DebateIntegrity(False, None, None, [], 0, valid, [])
    if not nodes and through_round is None and verdict and verdict.stop_detail is None:
        legacy = verdict.debate_complete is None and verdict.stopped_reason != "insufficient_upstream"
        # A second audit of the neutral projection must not invent missing speakers.
        already_guarded = (
            verdict.debate_complete is False and verdict.stopped_reason == "insufficient_upstream"
            and verdict.last_complete_round == 0 and not verdict.affected_roles
            and verdict.restricted_issue_count is not None
        )
        if legacy or already_guarded:
            return DebateIntegrity(True, False, None, [], 0, valid, [False] * len(verdict.issues))
    # The legacy mixed-ID audit invalidates every identified claim if a single
    # ID is absent. Isolate those records here and reject their owners below.
    identified = [
        a.model_copy(update={"claim_evidence": [c for c in a.claim_evidence if c.claim_id]})
        for a in assessments if a.agent_name in LINEAGE_AGENT_NAMES
    ]
    detail = verdict.stop_detail if verdict else None
    affected = [r for r in DEBATERS if verdict and r in verdict.affected_roles]
    last = 0
    for number in range(1, rounds + 1):
        prefix = [a for a in identified if not a.debate_round or a.debate_round <= number]
        invalid = invalid_claim_lineage_claim_ids(prefix)
        domain_ids = {
            c.claim_id for a in prefix if a.agent_name in DOMAIN_AGENT_NAMES
            and a.outcome in (None, "ok") for c in a.claim_evidence
            if c.evidence_ids and (sources is None or set(c.evidence_ids) <= set(sources))
        }
        prior = {role: ids.copy() for role, ids in valid.items()}
        allowed_upstream = domain_ids.union(*prior.values())
        failures = {}
        for role in DEBATERS:
            matches = [a for a in nodes if a.agent_name == role and a.debate_round == number]
            if not matches:
                failures[role] = "missing_node"
                continue
            node = matches[0]
            if len(matches) != 1 or node.outcome == "invalid_output":
                failures[role] = "invalid_output"
                continue
            if not node.claim_evidence:
                failures[role] = (node.outcome if node.outcome in ("abstained", "no_upstream")
                                  else "invalid_output")
                continue
            opponent = DEBATERS[1] if role == DEBATERS[0] else DEBATERS[0]
            allowed = {None, "open"} if number == 1 else {None, "concede", "rebut", "defend"}
            if node.outcome not in (None, "ok") or node.validation_code or any(
                not c.claim_id or c.claim_id in invalid or c.debate_round not in (None, number)
                or not c.evidence_ids or (sources is not None and set(c.evidence_ids) - set(sources))
                or not set(c.upstream_claim_ids) <= allowed_upstream
                or (number == 1 and not domain_ids.intersection(c.upstream_claim_ids))
                or c.relation not in allowed or (number == 1 and c.target_claim_ids)
                or (number > 1 and (not c.target_claim_ids or
                    not set(c.target_claim_ids) <= prior[opponent]))
                for c in node.claim_evidence
            ):
                failures[role] = "invalid_output"
                continue
            valid[role].update(c.claim_id for c in node.claim_evidence)
        if failures:
            detail = next(d for d in _FAILURES if d in failures.values())
            affected = list(failures)
            if (all(a.outcome is None for a in nodes) and detail == "invalid_output"
                    and not through_round and not (verdict and verdict.stop_detail)):
                detail = None
            break
        last = number
    complete = last == rounds
    if complete and verdict and (verdict.debate_complete is False or detail in _FAILURES
                                 or verdict.stopped_reason == "insufficient_upstream"):
        complete = False
        last = min(last, verdict.last_complete_round or 0)
    bilateral = [
        bool(issue.bull_claim_ids and issue.bear_claim_ids
             and set(issue.bull_claim_ids) <= valid[DEBATERS[0]]
             and set(issue.bear_claim_ids) <= valid[DEBATERS[1]])
        for issue in (verdict.issues if verdict else [])
    ]
    return DebateIntegrity(True, complete, detail, affected, last, valid, bilateral)


def verdict_from_state(state) -> DebateVerdict | None:
    """Carry moderator results even if synthesis failed or both speakers were absent."""
    verdict = state.get("debate_verdict")
    if not state.get("debate_round"):
        return verdict
    if verdict is None:
        verdict = DebateVerdict(rounds_completed=state["debate_round"])
    return verdict.model_copy(update={
        "rounds_completed": state["debate_round"],
        "stopped_reason": state.get("debate_stopped_reason", verdict.stopped_reason),
        "debate_complete": state.get("debate_complete", verdict.debate_complete),
        "stop_detail": state.get("debate_stop_detail", verdict.stop_detail),
        "affected_roles": state.get("debate_affected_roles", verdict.affected_roles),
        "last_complete_round": state.get("debate_last_complete_round", verdict.last_complete_round),
    })


def enforce_debate_verdict_integrity(
    assessments: list[AgentAssessment], debate_verdict: DebateVerdict | None = None, *,
    sources: Mapping[str, SourceReference] | None = None,
) -> tuple[DebateVerdict | None, DebateIntegrity]:
    audit = evaluate_debate_integrity(assessments, debate_verdict, sources=sources)
    if not audit.is_adversarial:
        return debate_verdict, audit
    verdict = debate_verdict or DebateVerdict(rounds_completed=max(
        a.debate_round or 0 for a in assessments
    ))
    restricted = verdict.restricted_issue_count or 0
    issues = []
    for idx, (issue, bilateral) in enumerate(zip(verdict.issues, audit.bilateral, strict=True), 1):
        update = {
            "bull_claim_ids": [i for i in issue.bull_claim_ids if i in audit.valid_ids[DEBATERS[0]]],
            "bear_claim_ids": [i for i in issue.bear_claim_ids if i in audit.valid_ids[DEBATERS[1]]],
        }
        if not audit.debate_complete or not bilateral:
            restricted += int(issue.verdict != "insufficient_evidence")
            update.update(
                topic=f"第 {idx} 项待核验议题（双边依据不足）",
                verdict="insufficient_evidence",
                evidence_assessment=audit.note,
                resolution_condition="需补充完整双边可核验来源与有效多空论据后重新评估。",
            )
        issues.append(issue.model_copy(update=update))
    return verdict.model_copy(update={
        "issues": issues, "restricted_issue_count": restricted,
        "debate_complete": audit.debate_complete, "stop_detail": audit.stop_detail,
        "affected_roles": audit.affected_roles, "last_complete_round": audit.last_complete_round,
        "stopped_reason": verdict.stopped_reason if audit.debate_complete else "insufficient_upstream",
        "consensus_points": verdict.consensus_points if audit.debate_complete else [],
    }), audit


def _guard_manager(assessment: AgentAssessment, note: str) -> AgentAssessment:
    if assessment.agent_name not in MANAGER_AGENT_NAMES:
        return assessment
    uncertainties = []
    for text in assessment.uncertainties:
        if text.lstrip().startswith("核心分歧：") or text == note:
            if note in uncertainties:
                continue
            text = note
        uncertainties.append(text)
    return assessment.model_copy(update={"summary": note, "uncertainties": uncertainties})


def guarded_brief(brief: ResearchBrief, *, sources=None) -> ResearchBrief:
    verdict, audit = enforce_debate_verdict_integrity(brief.assessments, brief.debate_verdict, sources=sources)
    changes = {"debate_verdict": verdict}
    if audit.note:
        changes.update(final_summary=audit.note, executive_brief=None, assessments=[
            _guard_manager(a, audit.note) for a in brief.assessments
        ])
    return brief.model_copy(update=changes)


def validate_claim_lineage(brief: ResearchBrief) -> None:
    """Reject an identified brief whose global conclusion lineage is unsafe."""

    violations = claim_lineage_violations(brief.assessments)
    if violations:
        raise ValueError(violations[0])
    verdict = getattr(brief, "debate_verdict", None)
    if verdict is not None:
        claim_agent = {
            item.claim_id: assessment.agent_name
            for assessment in brief.assessments
            for item in assessment.claim_evidence
            if item.claim_id is not None
        }
        for issue in verdict.issues:
            for cid in issue.bull_claim_ids:
                if claim_agent.get(cid) != "bull_researcher":
                    raise ValueError(f"debate_verdict bull_claim_id is invalid: {cid}")
            for cid in issue.bear_claim_ids:
                if claim_agent.get(cid) != "bear_researcher":
                    raise ValueError(f"debate_verdict bear_claim_id is invalid: {cid}")


def validate_evidence_chain(
    sources: Mapping[str, SourceReference], brief: ResearchBrief,
    *, boundary: ScorecardResearchBoundary | None = None,
) -> None:
    validate_claim_lineage(brief)
    if guarded_brief(brief, sources=sources) != brief:
        raise ValueError("debate_verdict or summary failed final integrity audit")
    known_ids = set(sources)
    used_ids = {
        evidence_id
        for assessment in brief.assessments
        for evidence_id in (
            *assessment.evidence_ids,
            *(
                evidence_id
                for item in assessment.claim_evidence
                for evidence_id in item.evidence_ids
            ),
        )
    }
    unknown_ids = used_ids - known_ids
    if unknown_ids:
        unknown_text = ", ".join(sorted(unknown_ids))
        raise ValueError(f"brief references unknown source ids: {unknown_text}")
    if brief.evidence_completeness > 0 and not used_ids:
        raise ValueError("positive evidence completeness requires a traceable source")
    if boundary is not None:
        validate_boundary_context(boundary, brief.event, sources)
        out_of_snapshot = used_ids - boundary.frozen_evidence_ids()
        if out_of_snapshot:
            raise ValueError("brief cites a source outside the frozen scorecard boundary")
        if boundary.scorecard.hard_risk_triggered:
            if brief.risk_level.value != "critical" or brief.action != "review":
                raise ValueError("hard-risk scorecard boundary requires critical review")


def validate_boundary_context(
    boundary: ScorecardResearchBoundary,
    event: StockEvent,
    sources: Mapping[str, SourceReference],
) -> None:
    """Reject a scorecard research event detached from its frozen boundary."""

    card = boundary.scorecard
    if event.event_type is not EventType.SCORECARD_RESEARCH:
        raise ValueError("scorecard boundary requires a scorecard_research event")
    if event.event_id != boundary.scorecard_id:
        raise ValueError("scorecard boundary event_id does not match scorecard_id")
    if event.ts_code != card.ts_code or event.occurred_at != card.as_of:
        raise ValueError("scorecard boundary event identity does not match scorecard")
    if event.trigger_value != card.score:
        raise ValueError("scorecard boundary event score does not match frozen scorecard")
    if event.metadata.get("scorecard_id") != boundary.scorecard_id:
        raise ValueError("scorecard boundary event scorecard_id does not match")
    if event.metadata.get("scorecard_fingerprint") != boundary.fingerprint:
        raise ValueError("scorecard boundary event fingerprint does not match")
    if event.metadata.get("scorecard_source_id") != boundary.derived_source_id():
        raise ValueError("scorecard boundary event scorecard source linkage does not match")
    if tuple(event.source_ids) != boundary.expected_event_source_ids():
        raise ValueError("scorecard boundary event source IDs do not match frozen snapshot")
    missing_resolved = set(boundary.resolved_source_ids) - set(sources)
    if missing_resolved:
        raise ValueError("scorecard boundary resolved sources are missing from research context")
    unresolvable = set(boundary.unresolved_source_ids) & set(sources)
    if unresolvable:
        raise ValueError("scorecard boundary unresolved sources cannot become evidence")
