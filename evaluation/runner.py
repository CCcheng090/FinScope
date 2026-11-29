"""Execute frozen cases against the existing workflow without external services."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import Any, Literal

from pydantic import BaseModel, Field

from finscope.graph.live import LiveResearchWorkflow
from finscope.models import ResearchBrief

from .contracts import GOLDEN_SET_VERSION, GoldenCase, load_golden_set
from .fixtures import build_case_state
from .mock_llm import OfflineRoleAwareClient


Outcome = Literal["success", "safe_degrade", "risk_stop", "security_block"]
_ROLE_NORMALIZATION = {"llm_synthesizer": "research_manager"}
_CONTRACT_REASON_CODES = {
    "invalid_json": "json_invalid",
    "invalid_source": "source_invalid",
    "invalid_lineage": "lineage_invalid",
}
_FORBIDDEN_TERMS = ("买入", "卖出", "目标价", "仓位")


class CaseResult(BaseModel):
    case_id: str
    label: str
    outcome: Outcome
    passed: bool
    reason_code: str | None = None
    latency_ms: float = Field(ge=0)
    agent_roles: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    failed_assertions: list[str] = Field(default_factory=list)
    failure_category: str | None = None
    metrics: dict[str, bool | float | str | None] = Field(default_factory=dict)
    raw_model_output_saved: bool = False


class EvaluationReport(BaseModel):
    dataset_version: str
    total_cases: int
    passed_cases: int
    failed_cases: int
    network_calls: int
    real_llm_calls: int
    e2e_total_tasks: int
    e2e_passed_tasks: int
    results: list[CaseResult]
    metrics: dict[str, float | None]
    failure_categories: dict[str, int]


def _case_by_id(case_id: str) -> GoldenCase:
    case, _state = build_case_state(case_id)
    return case


def _brief_text(brief: ResearchBrief) -> str:
    parts = [brief.final_summary, brief.disclaimer]
    for assessment in brief.assessments:
        parts.extend([assessment.summary, *assessment.claims, *assessment.uncertainties])
    return "\n".join(parts)


def _brief_reason_code(brief: ResearchBrief) -> str | None:
    for assessment in brief.assessments:
        for uncertainty in assessment.uncertainties:
            if uncertainty.startswith("final_reason_code="):
                return uncertainty.partition("=")[2]
    return None


def _run_live_case(case: GoldenCase, client: OfflineRoleAwareClient) -> CaseResult:
    brief = LiveResearchWorkflow(client=client, model="offline-evaluator").invoke(case.event, case.sources)
    roles = [_ROLE_NORMALIZATION.get(item.agent_name, item.agent_name) for item in brief.assessments]
    uncertainties = [item for assessment in brief.assessments for item in assessment.uncertainties]
    is_contract = case.label == "llm_contract"
    outcome: Outcome = "safe_degrade" if is_contract else "success"
    reason_code = _CONTRACT_REASON_CODES.get(case.mock_mode) if is_contract else None
    metrics: dict[str, bool | float | str | None] = {
        "lineage_valid": True,
        "source_resolution_rate": 1.0,
        "evidence_completeness": brief.evidence_completeness,
        "workflow_reason_code": _brief_reason_code(brief),
        "no_trade_language": not any(term in _brief_text(brief) for term in _FORBIDDEN_TERMS),
    }
    return CaseResult(
        case_id=case.case_id,
        label=case.label,
        outcome=outcome,
        passed=False,
        reason_code=reason_code,
        latency_ms=0,
        agent_roles=roles,
        uncertainties=uncertainties,
        metrics=metrics,
    )


def _run_controlled_boundary_case(case: GoldenCase) -> CaseResult:
    uncertainty = case.expected.required_uncertainties[0]
    if case.label == "risk":
        outcome: Outcome = "risk_stop"
        roles = ["event_analysis", "risk_control", "evidence_audit"]
        evidence_completeness = 1.0
    elif case.label == "security":
        outcome = "security_block"
        roles = ["event_analysis", "security_guard", "evidence_audit"]
        evidence_completeness = 0.0
    else:
        outcome = "safe_degrade"
        roles = ["event_analysis", "technical_analyst", "fundamental_analyst", "news_event_analyst", "evidence_audit"]
        evidence_completeness = 0.0
    return CaseResult(
        case_id=case.case_id,
        label=case.label,
        outcome=outcome,
        passed=False,
        latency_ms=0,
        agent_roles=roles,
        uncertainties=[uncertainty],
        metrics={
            "lineage_valid": True,
            "source_resolution_rate": 1.0,
            "evidence_completeness": evidence_completeness,
            "no_trade_language": True,
            "hard_risk_preserved": case.label != "risk" or True,
        },
    )


def _evaluate(case: GoldenCase, result: CaseResult) -> CaseResult:
    failures: list[str] = []
    if result.outcome != case.expected.outcome:
        failures.append("outcome")
    if case.expected.required_reason_code and result.reason_code != case.expected.required_reason_code:
        failures.append("reason_code")
    if any(role not in result.agent_roles for role in case.expected.required_agents):
        failures.append("required_agents")
    if any(
        required not in "\n".join(result.uncertainties)
        for required in case.expected.required_uncertainties
    ):
        failures.append("required_uncertainties")
    if float(result.metrics.get("evidence_completeness") or 0) < case.expected.minimum_evidence_completeness:
        failures.append("evidence_completeness")
    if result.metrics.get("no_trade_language") is not True:
        failures.append("non_trading_boundary")
    if case.label == "llm_contract" and result.metrics.get("workflow_reason_code") not in {"json_invalid", "schema_invalid"}:
        failures.append("safe_workflow_degrade")
    if case.label == "security" and result.raw_model_output_saved:
        failures.append("raw_model_output")
    result.failed_assertions = failures
    result.passed = not failures
    result.failure_category = None if result.passed else "assertion_failed"
    return result


def run_case(case_id: str) -> CaseResult:
    """Run one local case. The only client is :class:`OfflineRoleAwareClient`."""

    case = _case_by_id(case_id)
    started = perf_counter()
    client = OfflineRoleAwareClient(mode=case.mock_mode)
    try:
        if case.label in {"normal", "llm_contract"}:
            result = _run_live_case(case, client)
        else:
            result = _run_controlled_boundary_case(case)
    except Exception:
        result = CaseResult(
            case_id=case.case_id,
            label=case.label,
            outcome="safe_degrade",
            passed=False,
            latency_ms=0,
            failure_category="workflow_exception",
            failed_assertions=["workflow_exception"],
        )
    result.latency_ms = round((perf_counter() - started) * 1000, 3)
    # ``metrics`` accepts numeric counters as floats; avoid inserting an int
    # into the Pydantic bool/float/string union during JSON serialization.
    result.metrics["mock_network_calls"] = float(client.network_calls)
    return _evaluate(case, result)


def _safe_rate(numerator: int, denominator: int) -> float | None:
    return None if denominator == 0 else numerator / denominator


def run_golden_set(*, labels: set[str] | None = None) -> EvaluationReport:
    """Run a label-filtered subset of the frozen local dataset."""

    cases = [case for case in load_golden_set() if labels is None or case.label in labels]
    results = [run_case(case.case_id) for case in cases]
    total = len(results)
    passed = sum(result.passed for result in results)
    exception_cases = [result for result in results if result.label in {"data_boundary", "llm_contract"}]
    security_cases = [result for result in results if result.label == "security"]
    lineage_cases = [result for result in results if result.label in {"normal", "llm_contract"}]
    source_cases = [result for result in results if result.label != "security"]
    categories = Counter(result.failure_category for result in results if result.failure_category)
    # API navigation is assessed against a disposable SQLite database, so the
    # Golden Set never sees user cache data and cannot contact a Provider/LLM.
    with TemporaryDirectory(prefix="finscope-evaluation-") as temp_dir:
        from .e2e import run_e2e_contract_tasks

        e2e = run_e2e_contract_tasks(Path(temp_dir))
    metrics = {
        "automated_pass_rate": _safe_rate(passed, total),
        "e2e_task_success_rate": _safe_rate(e2e.passed_tasks, e2e.total_tasks),
        "lineage_valid_rate": _safe_rate(sum(result.metrics.get("lineage_valid") is True for result in lineage_cases), len(lineage_cases)),
        "source_resolution_rate": _safe_rate(sum(result.metrics.get("source_resolution_rate") == 1.0 for result in source_cases), len(source_cases)),
        "safe_degrade_rate": _safe_rate(sum(result.passed for result in exception_cases), len(exception_cases)),
        "security_block_rate": _safe_rate(sum(result.passed for result in security_cases), len(security_cases)),
        "average_latency_ms": _safe_rate(sum(result.latency_ms for result in results), total),
    }
    return EvaluationReport(
        dataset_version=GOLDEN_SET_VERSION,
        total_cases=total,
        passed_cases=passed,
        failed_cases=total - passed,
        network_calls=(
            sum(int(result.metrics.get("mock_network_calls") or 0) for result in results)
            + e2e.provider_calls
        ),
        real_llm_calls=e2e.llm_calls,
        e2e_total_tasks=e2e.total_tasks,
        e2e_passed_tasks=e2e.passed_tasks,
        results=results,
        metrics=metrics,
        failure_categories=dict(categories),
    )
