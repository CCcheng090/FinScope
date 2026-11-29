from fastapi.testclient import TestClient

from finscope.api.main import create_app
from finscope.config import Settings
from finscope.services.actions import ActionOutcome
from finscope.storage import SQLiteRepository


class _ActionSpy:
    def __init__(self) -> None:
        self.generate_calls: list[str] = []

    def generate_research(self, ts_code: str) -> ActionOutcome:
        self.generate_calls.append(ts_code)
        return ActionOutcome("generate_research", "succeeded", details={"run_id": "offline-run"})


def _client(tmp_path) -> tuple[TestClient, _ActionSpy]:
    repository = SQLiteRepository(tmp_path / "evaluation-api.sqlite3")
    app = create_app(Settings(database_path=tmp_path / "evaluation-api.sqlite3"), repository)
    action_spy = _ActionSpy()
    app.state.action_service = action_spy
    return TestClient(app), action_spy


def test_read_routes_do_not_call_explicit_action_service(tmp_path) -> None:
    client, action_spy = _client(tmp_path)

    assert client.get("/api/v1/overview").status_code == 200
    assert client.get("/api/v1/research-runs").status_code == 200
    assert client.get("/api/v1/market-rankings").status_code == 200
    assert action_spy.generate_calls == []


def test_research_generation_is_an_explicit_post_only_operation(tmp_path) -> None:
    client, action_spy = _client(tmp_path)

    assert client.get("/api/v1/stocks/600001.SH/research-runs").status_code in {404, 405}
    response = client.post("/api/v1/stocks/600001.SH/research-runs")

    assert response.status_code == 200
    assert action_spy.generate_calls == ["600001.SH"]
