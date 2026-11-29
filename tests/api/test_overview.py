"""Read-only contracts for the candidate overview endpoint."""

from __future__ import annotations

from datetime import datetime
import sqlite3
from types import SimpleNamespace

import pytest

from finscope.data import Security
from finscope.models import SourceReference
from finscope.research import AttentionRating, IndustryKind, ResearchScorecard, ResearchStyle
from finscope.api.schemas.overview import CandidateRiskStatusDTO
from finscope.services.read_models import _candidate_risk_status
from finscope.watchlist import WatchlistEntry


AS_OF = datetime(2026, 7, 25, 18, 0)


def _card() -> ResearchScorecard:
    return ResearchScorecard(
        ts_code="600519.SH", as_of=AS_OF, style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.UNKNOWN, score=64.0,
        rating=AttentionRating.MODERATE, coverage_rate=0.6,
        factor_scores={"fundamental": None, "valuation": None, "technical": 64.0, "event": None},
        hard_risk_triggered=False, data_gaps=("财务数据未覆盖",),
        risk_not_covered=("质押",), source_ids=(), policy_version="attention-v2",
        deep_research_eligible=True,
    )


def test_overview_uses_enabled_local_watchlist_and_never_claims_csi300(api_client, api_repository) -> None:
    api_repository.upsert_securities([Security(ts_code="600519.SH", name="贵州茅台")])
    api_repository.upsert_watchlist_entry(WatchlistEntry(ts_code="600519.SH", name="贵州茅台"))
    api_repository.save_scorecards([_card()])
    api_repository.add_notification(
        ts_code="600519.SH", category="new_candidate", title="候选", body="本地缓存候选",
    )

    response = api_client.get("/api/v1/overview")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["scan_scope"] == "已启用自选股真实缓存"
    assert data["csi300_scan"]["status"] == "未接通"
    assert data["csi300_scan"]["member_count"] == 0
    assert data["csi300_candidates"] == []
    assert data["candidates"] == [{
        "ts_code": "600519.SH", "name": "贵州茅台", "rating": "适度关注",
        "score": 64.0, "coverage_rate": 0.6, "hard_risk_triggered": False,
        "risk_penalty": 0.0,
        "risk_status": {
            "label": "硬风险核查未覆盖", "tone": "uncovered",
            "qualified_wording": "尚无已保存的硬风险核查快照；数据缺失不代表无风险。",
        },
        "reason": "数据覆盖率限制；财务数据未覆盖",
        "as_of": "2026-07-25T18:00:00", "data_gaps": ["财务数据未覆盖"],
    }]
    assert data["unread_notifications"] == {"count": 1}


def test_overview_does_not_claim_an_incomplete_csi300_directory_is_connected(api_client, api_repository) -> None:
    api_repository.upsert_sources([
        SourceReference(
            source_id="broken-csi300-source", source_type="market", title="不完整目录",
            published_at=datetime(2026, 7, 27, 18, 0), excerpt="目录条目不完整",
        ),
    ])
    with sqlite3.connect(api_repository.database_path) as connection:
        connection.execute(
            "INSERT INTO csi300_constituents (ts_code, name, as_of, source_id, synced_at) VALUES (?, ?, ?, ?, ?)",
            ("600000.SH", "浦发银行", "2026-07-27T00:00:00", "broken-csi300-source", "2026-07-27T18:00:00"),
        )
        connection.execute(
            "INSERT INTO csi300_universe_status (status_id, status, checked_at, as_of, source_id, error_code) VALUES (1, 'available', ?, ?, ?, NULL)",
            ("2026-07-27T18:00:00", "2026-07-27T00:00:00", "broken-csi300-source"),
        )

    response = api_client.get("/api/v1/overview")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["csi300_scan"]["status"] == "来源不可用（目录不完整）"
    assert data["csi300_scan"]["member_count"] == 1
    assert data["csi300_scan"]["error_code"] == "invalid_data"
    assert data["csi300_candidates"] == []


def test_overview_projects_backend_owned_risk_semantics_not_browser_heuristics(api_client, api_repository) -> None:
    """A data gap must not let a browser claim it knows the hard-risk result."""

    api_repository.upsert_securities([Security(ts_code="600519.SH", name="贵州茅台")])
    api_repository.upsert_watchlist_entry(WatchlistEntry(ts_code="600519.SH", name="贵州茅台"))
    api_repository.save_scorecards([_card()])

    response = api_client.get("/api/v1/overview")

    assert response.status_code == 200
    candidate = response.json()["data"]["candidates"][0]
    # `_card` has a data gap but no persisted risk-check snapshot. A frontend
    # heuristic would previously paint it amber merely for the gap; the API
    # must instead expose the deterministic, qualified risk state directly.
    assert candidate["risk_status"] == {
        "label": "硬风险核查未覆盖",
        "tone": "uncovered",
        "qualified_wording": "尚无已保存的硬风险核查快照；数据缺失不代表无风险。",
    }


def test_overview_empty_cache_is_unavailable_not_demo(api_client) -> None:
    response = api_client.get("/api/v1/overview")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["candidates"] == []
    assert data["latest_scheduled_scan"] is None
    assert data["unread_notifications"] == {"count": 0}
    assert "demo" not in response.text.lower()


@pytest.mark.parametrize(("hard_triggered", "states", "expected"), [
    (True, (), ("已触发硬风险熔断", "risk")),
    (False, ("verified_present",), ("存在已验证熔断项", "risk")),
    (False, ("verified_absent",), ("未发现已验证硬风险熔断", "uncovered")),
    (False, ("stale",), ("硬风险核查数据过期", "watch")),
    (False, ("unavailable",), ("硬风险来源不可用", "uncovered")),
    (False, ("not_covered",), ("硬风险核查未覆盖", "uncovered")),
    (False, (), ("硬风险核查未覆盖", "uncovered")),
])
def test_candidate_risk_status_table_is_backend_owned(hard_triggered, states, expected) -> None:
    """Every persisted hard-risk state maps to one closed API semantic tone."""

    repository = SimpleNamespace(get_risk_snapshot=lambda _code: SimpleNamespace(
        checks=tuple(SimpleNamespace(status=SimpleNamespace(value=state)) for state in states),
    ))
    status = _candidate_risk_status(repository, SimpleNamespace(ts_code="600519.SH", hard_risk_triggered=hard_triggered))

    assert (status["label"], status["tone"]) == expected
    assert CandidateRiskStatusDTO.model_validate(status).tone in {"positive", "watch", "risk", "info", "uncovered", "neutral"}


def test_candidate_risk_tone_is_a_closed_api_contract() -> None:
    with pytest.raises(ValueError):
        CandidateRiskStatusDTO(label="任意", tone="not-a-tone", qualified_wording="限定语")
