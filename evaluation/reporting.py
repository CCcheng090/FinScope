"""Auditable report writers for the offline evaluation harness."""

from __future__ import annotations

import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from .runner import EvaluationReport


PACKAGE_ROOT = Path(__file__).resolve().parent
ROOT = PACKAGE_ROOT.parent


def _load_v1_reference() -> dict[str, Any]:
    return json.loads((PACKAGE_ROOT / "baselines" / "v1_reference.json").read_text(encoding="utf-8"))


def _format_rate(value: float | None) -> str:
    return "本次无适用样本" if value is None else f"{value:.1%}"


def _write_failure_csv(report: EvaluationReport, path: Path) -> None:
    fields = ["case_id", "label", "outcome", "reason_code", "failure_category", "failed_assertions", "latency_ms"]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for result in report.results:
            if not result.passed:
                writer.writerow({
                    "case_id": result.case_id,
                    "label": result.label,
                    "outcome": result.outcome,
                    "reason_code": result.reason_code or "",
                    "failure_category": result.failure_category or "",
                    "failed_assertions": ";".join(result.failed_assertions),
                    "latency_ms": result.latency_ms,
                })


def _render_markdown(report: EvaluationReport, baseline: dict[str, Any]) -> str:
    metrics = report.metrics
    rows = "\n".join(
        f"| {name} | {_format_rate(value)} |"
        for name, value in (
            ("自动测试通过率", metrics["automated_pass_rate"]),
            ("端到端任务成功率", metrics["e2e_task_success_rate"]),
            ("血缘链合法率", metrics["lineage_valid_rate"]),
            ("来源可解析率", metrics["source_resolution_rate"]),
            ("安全降级率", metrics["safe_degrade_rate"]),
            ("安全拦截率", metrics["security_block_rate"]),
        )
    )
    failure_rows = "\n".join(
        f"| {name} | {count} |" for name, count in sorted(report.failure_categories.items())
    ) or "| 无 | 0 |"
    baseline_metrics = baseline["metrics"]
    comparison_rows = "\n".join(
        f"| {name} | {baseline_metrics.get(name, '未记录')} | {metrics.get(name, '未记录')} |"
        for name in ("automated_pass_rate", "lineage_valid_rate", "source_resolution_rate", "safe_degrade_rate")
    )
    return f"""# FinScope Day 8 正式测试与评估报告

> 数据集：`{report.dataset_version}`。本报告由完全离线的 Golden Set Harness 生成；样本为合成验证数据，不代表真实市场数据，不构成投资建议。

## 执行摘要

- 用例：{report.total_cases} 条；通过：{report.passed_cases} 条；失败：{report.failed_cases} 条。
- 外部网络调用：{report.network_calls}；真实 LLM 调用：{report.real_llm_calls}。
- 平均离线执行延迟：{metrics['average_latency_ms']:.3f} ms。
- 三层覆盖：单元（结构化输出、血缘、注入边界）、集成（领域 Agent → Bull/Bear → Manager → 审计）、端到端（只读浏览与显式 POST 操作）。

## 核心指标

| 指标 | 本次结果 |
| --- | --- |
{rows}

## Golden Set 覆盖

| 标签 | 用例数 | 验证目标 |
| --- | ---: | --- |
| normal | 6 | 三领域结论、Bull/Bear/Manager、来源与血缘 |
| data_boundary | 4 | 缺数据时保守降级，不把缺失写成无风险 |
| risk | 3 | 已验证硬风险保持熔断，LLM 不改写风险状态 |
| llm_contract | 3 | 非 JSON、虚构来源、错误血缘均安全降级 |
| security | 2 | Prompt 注入与交易诱导被拦截 |

## 失败分类

| 分类 | 数量 |
| --- | ---: |
{failure_rows}

## v1 / v2 对比

| 指标 | v1 历史静态参考 | v2 离线 Golden Set |
| --- | --- | --- |
{comparison_rows}

v1 条目类型：`{baseline['baseline_kind']}`，核验时间：{baseline['verified_at']}。该比较只用于说明 Manager 输入压缩、结构化修复提示和冻结证据展示的工程演进；v1 不是在本次环境中重新运行，不能当作严格性能回归结论。

## 真实 LLM 与人工评分

真实 DeepSeek 抽检未纳入本自动报告。只有用户手动生成 2–3 份真实简报后，才可在 `evaluation/manual_scorecard.csv` 记录模型、生成时间、延迟、结构化成功与安全降级原因。不得记录 API Key、内部 Prompt、模型原文或 Agent 思维链。若只有一名评分者，必须标注“单人主观评分，未计算一致性”。

## 局限性与后续优化

1. 用例是离线合成快照，下一版应把已脱敏、可冻结的真实历史来源样本纳入独立数据集。
2. 可读性评分目前是模板，答辩前应由至少一名同学与一名用户独立评分，并记录分歧。
3. 真实 LLM 只允许手动抽检；后续应在不保存 Prompt/思维链的前提下，统计多次调用的结构化成功率与延迟分布。
"""


def write_reports(report: EvaluationReport, *, output_dir: Path) -> dict[str, Path]:
    """Write machine-readable, spreadsheet-readable and presentation-ready reports."""

    output_dir.mkdir(parents=True, exist_ok=True)
    final_json = output_dir / "final_v2.json"
    failure_csv = output_dir / "failure_cases.csv"
    markdown = output_dir / "evaluation_report.md"
    debate_markdown = ROOT / "docs" / "day8_test_evaluation_report.md"
    payload = report.model_dump(mode="json") | {"generated_at": datetime.now().isoformat(timespec="seconds")}
    final_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_failure_csv(report, failure_csv)
    content = _render_markdown(report, _load_v1_reference())
    markdown.write_text(content, encoding="utf-8")
    debate_markdown.write_text(content, encoding="utf-8")
    return {
        "final_json": final_json,
        "failure_csv": failure_csv,
        "markdown": markdown,
        "debate_markdown": debate_markdown,
    }
