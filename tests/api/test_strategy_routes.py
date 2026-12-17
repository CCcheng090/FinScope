"""API boundary tests verifying strategy GET endpoints are strictly read-only and reject invalid POSTs."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from finscope.api.main import create_app
from finscope.config import Settings
from finscope.storage import SQLiteRepository


def test_strategy_get_routes_are_strictly_read_only_and_reject_invalid_post_inputs(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "strategy_routes.sqlite3"
    repo = SQLiteRepository(db_path)
    app = create_app(
        settings=Settings(
            environment="test",
            database_path=db_path,
            auto_warmup=False,
            llm_api_key="sk-never-leak-strategy-route-9999",
            tushare_token="ts-never-leak-strategy-route-8888",
        ),
        repository=repo,
    )
    client = TestClient(app)

    r_agent = client.get("/api/v1/operations/agent-strategies")
    r_score = client.get("/api/v1/operations/scoring-strategies")
    assert r_agent.status_code == 200
    assert r_score.status_code == 200
    assert "sk-never-leak-strategy-route-9999" not in r_agent.text
    assert "ts-never-leak-strategy-route-8888" not in r_score.text

    # Read-only GET must not create any runtime_settings rows
    overrides, _ = repo.get_runtime_settings()
    assert overrides == {}

    # Reject unknown pack / unknown strategy / extra fields
    assert client.post(
        "/api/v1/operations/agent-strategies/active",
        json={"pack_id": "nonexistent_pack"},
    ).status_code == 422
    assert client.post(
        "/api/v1/operations/scoring-strategies/activate",
        json={"strategy_id": "nonexistent_strategy"},
    ).status_code == 422
    assert client.post(
        "/api/v1/operations/scoring-strategies/preview-diff",
        json={"candidate_strategy_id": "attention_v4_short_momentum"},
    ).status_code == 404
    assert client.post(
        "/api/v1/operations/scoring-strategies/activate",
        json={"strategy_id": "attention_v4_a_share_balanced", "extra_field": 1},
    ).status_code == 422
