"""P5 production smoke contracts: offline operations, safe retry, and Compose boundaries."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_run_once_retry_is_explicit_forwarded_and_failed_outcome_is_nonzero(
    tmp_path, capsys, monkeypatch,
) -> None:
    from finscope import cli
    from finscope.config import Settings

    settings = Settings(
        database_path=tmp_path / "retry.sqlite3",
        tushare_token="private-market-token",
        llm_api_key="private-llm-key",
    )
    monkeypatch.setattr(cli.Settings, "from_env", classmethod(lambda cls: settings))
    captured: dict[str, object] = {}

    def failed_runner(_repository, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            status="failed", error_code="cache_scan_failed",
            run=SimpleNamespace(
                scope="watchlist_cache", trading_date="2026-07-25",
                scanned_count=0, candidate_count=0, notification_count=0,
            ),
        )

    monkeypatch.setattr(cli, "run_scheduled_cache_scan", failed_runner)

    assert cli.main(["scheduler", "--run-once", "--retry-failed"]) == 1
    output = capsys.readouterr().out
    report = json.loads(output)
    assert captured["retry_failed"] is True
    assert report["status"] == "failed"
    assert report["error_code"] == "cache_scan_failed"
    assert "private-market-token" not in output
    assert "private-llm-key" not in output


def test_retry_failed_is_rejected_without_run_once_before_loading_settings(monkeypatch) -> None:
    from finscope import cli

    monkeypatch.setattr(
        cli.Settings, "from_env", classmethod(lambda cls: pytest.fail("invalid CLI must not load settings")),
    )

    with pytest.raises(SystemExit) as exc_info:
        cli.main(["scheduler", "--retry-failed"])

    assert exc_info.value.code == 2


def test_normal_run_once_forwards_retry_false(tmp_path, capsys, monkeypatch) -> None:
    from finscope import cli
    from finscope.config import Settings

    monkeypatch.setattr(
        cli.Settings, "from_env",
        classmethod(lambda cls: Settings(database_path=tmp_path / "normal.sqlite3")),
    )
    seen: dict[str, object] = {}

    def succeeded_runner(_repository, **kwargs):
        seen.update(kwargs)
        return SimpleNamespace(status="succeeded", error_code=None, run=None)

    monkeypatch.setattr(cli, "run_scheduled_cache_scan", succeeded_runner)
    assert cli.main(["scheduler", "--run-once"]) == 0
    assert seen["retry_failed"] is False
    assert json.loads(capsys.readouterr().out)["status"] == "succeeded"


def test_health_smoke_loads_no_provider_llm_or_network_client_modules(tmp_path) -> None:
    code = """
import json, os, sys
sys.path.insert(0, os.path.abspath('src'))
os.environ['FINSCOPE_DATABASE_PATH'] = r'%s'
from finscope import cli
exit_code = cli.main(['health'])
forbidden = sorted(name for name in sys.modules if (
    name.startswith('finscope.data.akshare') or name.startswith('finscope.data.tushare')
    or name.startswith('finscope.agents') or name in {'openai', 'requests'}))
print(json.dumps({'exit_code': exit_code, 'forbidden': forbidden}))
""" % str(tmp_path / "health.sqlite3").replace("\\", "\\\\")
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True,
        env=os.environ.copy(),
    )

    assert json.loads(result.stdout.splitlines()[-1]) == {"exit_code": 0, "forbidden": []}


def test_compose_validation_instruction_is_sanitized_and_scheduler_is_offline() -> None:
    yaml = pytest.importorskip("yaml")
    compose = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    scheduler = compose["services"]["scheduler"]
    docs = [
        (ROOT / "README.md").read_text(encoding="utf-8"),
        (ROOT / "docs" / "deployment_operations.md").read_text(encoding="utf-8"),
    ]

    safe_command = "docker compose config --no-interpolate --quiet"
    for document in docs:
        assert safe_command in document
        command_lines = [line.strip() for line in document.splitlines() if line.strip().startswith("docker compose config")]
        assert command_lines and all(line == safe_command for line in command_lines)
    assert "interpolated" in docs[1]
    assert scheduler["network_mode"] == "none"
    assert scheduler["environment"]["FINSCOPE_LLM_ENABLED"] == "false"
    assert {"TUSHARE_TOKEN", "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"}.isdisjoint(
        scheduler["environment"]
    )
    assert scheduler["command"] == ["python", "-m", "finscope.cli", "scheduler"]


def test_compose_validation_quietly_checks_uninterpolated_configuration() -> None:
    if shutil.which("docker") is None:
        pytest.skip("Docker CLI is not installed")

    result = subprocess.run(
        ["docker", "compose", "config", "--no-interpolate", "--quiet"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""


def test_backup_instructions_use_a_powershell_timestamp_not_bash_substitution() -> None:
    operations = (ROOT / "docs" / "deployment_operations.md").read_text(encoding="utf-8")

    assert "$(date" not in operations
    assert '$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"' in operations
    assert "finscope-$timestamp.db" in operations


def test_health_ignores_invalid_scheduler_environment_without_a_traceback(tmp_path) -> None:
    environment = os.environ.copy()
    environment.update(
        FINSCOPE_DATABASE_PATH=str(tmp_path / "health.sqlite3"),
        SCHEDULED_SCAN_STALE_LEASE_MINUTES="not-a-number",
        TUSHARE_TOKEN="never-print-this-token",
    )
    code = """
import os, sys
sys.path.insert(0, os.path.abspath('src'))
from finscope import cli
raise SystemExit(cli.main(['health']))
"""

    result = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
        check=False, env=environment,
    )

    assert result.returncode == 0
    report = json.loads(result.stdout)
    assert report["schema_ready"] is True
    assert "Traceback" not in result.stderr
    assert "never-print-this-token" not in result.stdout + result.stderr
