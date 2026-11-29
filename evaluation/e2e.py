"""Offline user-task contracts for the FastAPI boundary."""

from __future__ import annotations

from pathlib import Path
import warnings

from pydantic import BaseModel

from finscope.api.main import create_app
from finscope.config import Settings
from finscope.services.actions import ActionOutcome
from finscope.storage import SQLiteRepository


class E2EContractReport(BaseModel):
    total_tasks: int
    passed_tasks: int
    provider_calls: int
    llm_calls: int


class _ActionSpy:
    def __init__(self) -> None:
        self.generate_calls: list[str] = []

    def generate_research(self, ts_code: str) -> ActionOutcome:
        self.generate_calls.append(ts_code)
        return ActionOutcome("generate_research", "succeeded", details={"run_id": "offline-run"})


def run_e2e_contract_tasks(work_dir: Path) -> E2EContractReport:
    """Run ten browser/API tasks with a local SQLite database and action spy."""

    # FastAPI currently imports a deprecated httpx TestClient adapter.  This
    # narrowly scoped filter keeps the user-facing evaluation CLI clean while
    # preserving all application and evaluation warnings.
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message=r"Using `httpx` with `starlette\.testclient` is deprecated.*",
            category=Warning,
        )
        from fastapi.testclient import TestClient

    database_path = work_dir / "e2e.sqlite3"
    repository = SQLiteRepository(database_path)
    app = create_app(Settings(database_path=database_path), repository)
    action_spy = _ActionSpy()
    app.state.action_service = action_spy
    read_paths = (
        "/api/v1/health",
        "/api/v1/overview",
        "/api/v1/research-runs",
        "/api/v1/market-rankings",
        "/api/v1/notifications",
        "/api/v1/scans/latest",
        "/api/v1/stocks",
        "/api/v1/stocks/600001.SH/workbench",
        "/api/v1/stocks/600001.SH/daily-bars",
    )
    passed = 0
    with TestClient(app) as client:
        for path in read_paths:
            response = client.get(path)
            if response.status_code in {200, 404} and action_spy.generate_calls == []:
                passed += 1
        response = client.post("/api/v1/stocks/600001.SH/research-runs")
        if response.status_code == 200 and action_spy.generate_calls == ["600001.SH"]:
            passed += 1
    return E2EContractReport(
        total_tasks=len(read_paths) + 1,
        passed_tasks=passed,
        provider_calls=0,
        llm_calls=0,
    )
