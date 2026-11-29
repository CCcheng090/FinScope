"""The archive endpoint must never backfill old records from current data."""

from __future__ import annotations

from datetime import datetime, timedelta

from finscope.models import SourceReference

from test_research import NOW, _archive


def test_research_detail_keeps_frozen_source_after_global_source_changes(api_client, api_repository) -> None:
    run_id = _archive(
        api_repository,
        source_url="https://source.example/evidence?access_token=frozen-secret-token",
    )
    api_repository.upsert_sources([SourceReference(
        source_id="market-1", source_type="market", title="今天的新行情", published_at=NOW + timedelta(days=1),
    )])

    response = api_client.get(f"/api/v1/research-runs/{run_id}")

    assert response.status_code == 200
    sources = response.json()["data"]["snapshot"]["sources"]
    assert sources["market-1"]["title"] == "冻结行情"
    assert "今天的新行情" not in response.text
    assert sources["market-1"]["url"] == "https://source.example/evidence"
    assert "frozen-secret-token" not in response.text
