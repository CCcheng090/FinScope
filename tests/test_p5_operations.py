"""Offline contracts for the operator-facing CLI health check."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.storage import SQLiteRepository


ROOT = Path(__file__).resolve().parents[1]


def _read_health(capsys, monkeypatch, database_path):
    from finscope import cli

    monkeypatch.setenv("FINSCOPE_DATABASE_PATH", str(database_path))
    assert cli.main(["health"]) == 0
    return json.loads(capsys.readouterr().out)


def test_health_reports_empty_database_without_treating_it_as_an_error(tmp_path, capsys, monkeypatch) -> None:
    report = _read_health(capsys, monkeypatch, tmp_path / "new.sqlite3")

    assert report["schema_ready"] is True
    assert report["daily_bar_count"] == 0
    assert report["latest_cache_at"] is None
    assert report["latest_scheduled_scan"] is None
    assert report["state"] == "no_cache"
    assert "secret" not in json.dumps(report).lower()


def test_health_reports_cached_bars_and_latest_failed_scan_safely(tmp_path, capsys, monkeypatch) -> None:
    database_path = tmp_path / "cached.sqlite3"
    repository = SQLiteRepository(database_path)
    security = Security(ts_code="600519.SH", name="贵州茅台")
    repository.upsert_securities([security])
    source = SourceReference(
        source_id="cache-source", source_type="market", title="本地日线",
        published_at=datetime(2026, 7, 25, 15, 0),
    )
    repository.upsert_sources([source])
    repository.upsert_daily_bars([DailyBar(
        ts_code=security.ts_code, traded_at=datetime(2026, 7, 25, 15, 0),
        open=100, high=101, low=99, close=100.5, volume=1000, source_id=source.source_id,
    )])
    claimed = repository.claim_scheduled_scan(
        scope="watchlist_cache", style="balanced", trading_date="2026-07-25",
        now=datetime(2026, 7, 25, 18, 0),
    )
    assert claimed is not None
    repository.finish_scheduled_scan(claimed.run_id, status="failed", error_code="scan_failed")

    report = _read_health(capsys, monkeypatch, database_path)

    assert report["daily_bar_count"] == 1
    assert report["latest_cache_at"] == "2026-07-25T15:00:00"
    assert report["state"] == "scheduled_failed"
    assert report["latest_scheduled_scan"] == {
        "status": "failed", "scope": "watchlist_cache", "trading_date": "2026-07-25",
        "error_code": "scan_failed",
    }


def test_health_command_imports_no_provider_or_llm_modules(tmp_path) -> None:
    code = """
import json, os, sys
sys.path.insert(0, os.path.abspath('src'))
os.environ['FINSCOPE_DATABASE_PATH'] = r'%s'
from finscope import cli
exit_code = cli.main(['health'])
loaded = sorted(name for name in sys.modules if (
    name.startswith('finscope.data.akshare') or name.startswith('finscope.data.tushare')
    or name.startswith('finscope.agents') or name == 'openai'))
print(json.dumps({'exit_code': exit_code, 'loaded': loaded}))
""" % str(tmp_path / "isolated.sqlite3").replace("\\", "\\\\")
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True, env=os.environ.copy(),
    )

    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload == {"exit_code": 0, "loaded": []}


def test_operations_documentation_covers_safe_deployment_boundaries() -> None:
    operations = (ROOT / "docs" / "deployment_operations.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")

    for required in (
        "docker compose up -d --build", "docker compose down", "docker compose ps",
        "python -m finscope.cli health", "18:00", "Asia/Shanghai", "network_mode: none",
        "finscope-data", "backup", "restore", "stale lease", "HS300", "自动交易",
    ):
        assert required in operations
    assert "deployment_operations.md" in readme
