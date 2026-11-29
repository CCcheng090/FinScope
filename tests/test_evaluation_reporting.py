import csv
import json
import os
import subprocess
import sys
import warnings

from evaluation.reporting import write_reports
from evaluation.runner import run_golden_set


def test_report_writer_creates_json_csv_and_markdown(tmp_path) -> None:
    output = write_reports(run_golden_set(), output_dir=tmp_path)

    assert set(output) == {"final_json", "failure_csv", "markdown", "debate_markdown"}
    payload = json.loads(output["final_json"].read_text(encoding="utf-8"))
    assert payload["metrics"]["automated_pass_rate"] == 1.0
    assert payload["network_calls"] == 0
    assert list(csv.DictReader(output["failure_csv"].open(encoding="utf-8-sig"))) == []
    assert "v1 / v2 对比" in output["markdown"].read_text(encoding="utf-8")


def test_metrics_report_failure_categories_without_hiding_failures(tmp_path) -> None:
    report = run_golden_set(labels={"llm_contract"})
    output = write_reports(report, output_dir=tmp_path)
    text = output["markdown"].read_text(encoding="utf-8")

    assert "安全降级率" in text
    assert "失败分类" in text


def test_evaluation_result_serializes_without_pydantic_type_warnings() -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        run_golden_set().model_dump(mode="json")


def test_cli_writes_offline_outputs_for_selected_label(tmp_path, monkeypatch) -> None:
    from evaluation.run_evaluation import main

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    exit_code = main(["--labels", "security", "--output-dir", str(tmp_path)])

    assert exit_code == 0
    assert (tmp_path / "final_v2.json").exists()
    assert "security" in (tmp_path / "evaluation_report.md").read_text(encoding="utf-8")


def test_cli_runs_from_project_root_without_pythonpath(tmp_path) -> None:
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    result = subprocess.run(
        [sys.executable, "-m", "evaluation.run_evaluation", "--labels", "security", "--output-dir", str(tmp_path)],
        cwd=".", env=environment, capture_output=True, text=True, check=False,
    )

    assert result.returncode == 0, result.stderr
    assert (tmp_path / "final_v2.json").exists()
    assert "StarletteDeprecationWarning" not in result.stderr
