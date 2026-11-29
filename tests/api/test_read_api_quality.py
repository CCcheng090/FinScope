"""Quality gates for typed, auditable, safe read-only API projections."""

from __future__ import annotations

from datetime import datetime

from finscope.models import SourceReference
from finscope.research import (
    FactAvailability, FactDomain, HardRiskCheck, RiskCheckStatus, RiskSnapshot, SourceStatus,
)

from test_stocks import AS_OF, CODE, _seed_stock


def test_workbench_retains_valid_sources_and_surfaces_individual_missing_provenance(api_client, api_repository) -> None:
    _seed_stock(api_repository)
    api_repository.upsert_sources([SourceReference(
        source_id="missing-risk-source", source_type="announcement", title="旧风险来源", published_at=AS_OF,
    )])
    api_repository.save_risk_snapshot(RiskSnapshot(
        ts_code=CODE, as_of=AS_OF, checks=(HardRiskCheck(
            risk_type="st_delisting", status=RiskCheckStatus.VERIFIED_ABSENT, as_of=AS_OF,
            source_ids=("missing-risk-source",), summary="旧风险核查记录。",
        ),),
    ))
    # Simulate a legacy/pruned source row while preserving the JSON risk snapshot.
    with api_repository._connection() as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("DELETE FROM sources WHERE source_id = ?", ("missing-risk-source",))
        connection.commit()

    response = api_client.get(f"/api/v1/stocks/{CODE}/workbench")

    assert response.status_code == 200
    data = response.json()["data"]
    assert [item["source_id"] for item in data["sources"]["items"]] == ["market-cache"]
    assert data["provenance"] == {
        "state": "partial", "missing_source_ids": ["missing-risk-source"],
    }


def test_workbench_never_exposes_untrusted_provider_or_endpoint_identifiers(api_client, api_repository) -> None:
    _seed_stock(api_repository)
    api_repository.save_source_status(SourceStatus(
        ts_code=CODE, domain=FactDomain.FINANCIAL,
        provider="provider-token-super-secret", endpoint="endpoint?access_token=super-secret",
        availability=FactAvailability.UNAVAILABLE, checked_at=AS_OF,
        error_code="token=super-secret",
    ))

    response = api_client.get(f"/api/v1/stocks/{CODE}/workbench")

    assert response.status_code == 200
    status = response.json()["data"]["source_statuses"]["items"][0]
    assert set(status) == {"ts_code", "domain", "availability", "checked_at", "as_of", "source_ids", "error_code"}
    assert "provider-token-super-secret" not in response.text
    assert "access_token" not in response.text
    assert "super-secret" not in response.text


def test_workbench_projects_cached_soft_risk_coverage_without_provider_calls(api_client, api_repository) -> None:
    _seed_stock(api_repository)
    api_repository.upsert_sources([SourceReference(
        source_id="soft-risk-pledge-source", source_type="announcement",
        title="股权质押核查", published_at=AS_OF,
    ), SourceReference(
        source_id="soft-risk-unlock-source", source_type="announcement",
        title="限售解禁核查", published_at=AS_OF,
    )])
    api_repository.save_source_status(SourceStatus(
        ts_code=CODE, domain=FactDomain.EVENT, provider="AKShare", endpoint="individual_pledge",
        availability=FactAvailability.AVAILABLE, checked_at=AS_OF, as_of=AS_OF,
        source_ids=("soft-risk-pledge-source",),
    ))
    api_repository.save_source_status(SourceStatus(
        ts_code=CODE, domain=FactDomain.EVENT, provider="TuShare", endpoint="share_float",
        availability=FactAvailability.UNAVAILABLE, checked_at=AS_OF, error_code="request_failed",
    ))
    api_repository.save_source_status(SourceStatus(
        ts_code=CODE, domain=FactDomain.EVENT, provider="AKShare", endpoint="share_float",
        availability=FactAvailability.AVAILABLE, checked_at=AS_OF, as_of=AS_OF,
        source_ids=("soft-risk-unlock-source",),
    ))

    response = api_client.get(f"/api/v1/stocks/{CODE}/workbench")

    assert response.status_code == 200
    coverage = response.json()["data"]["risk"]["soft_risk_coverage"]
    assert coverage["state"] == "部分已核查"
    assert coverage["items"] == [
        {"key": "pledge", "name": "股权质押", "state": "已核查", "source_ids": ["soft-risk-pledge-source"]},
        {"key": "shareholder_change", "name": "股东变动", "state": "未覆盖", "source_ids": []},
        {"key": "unlock", "name": "限售解禁", "state": "已核查", "source_ids": ["soft-risk-unlock-source"]},
    ]


def test_workbench_openapi_uses_typed_dto_with_a_safe_source_url(api_client) -> None:
    document = api_client.get("/openapi.json").json()
    components = document["components"]["schemas"]

    assert "WorkbenchDTO" in components
    assert "sources" in components["WorkbenchDTO"]["properties"]
    assert "url" in components["SourceDTO"]["properties"]


def test_workbench_exposes_sanitized_public_source_url(api_client, api_repository) -> None:
    _seed_stock(api_repository)
    api_repository.upsert_sources([SourceReference(
        source_id="public-announcement", source_type="announcement", title="公开公告",
        published_at=AS_OF,
        url="https://static.cninfo.com.cn/finalpage/notice.PDF?tracking=ignore#section",
    )])
    existing = api_repository.list_latest_scorecards()[0]
    api_repository.save_scorecards([existing.model_copy(update={
        "source_ids": (*existing.source_ids, "public-announcement"),
    })])

    response = api_client.get(f"/api/v1/stocks/{CODE}/workbench")

    assert response.status_code == 200
    sources = {item["source_id"]: item for item in response.json()["data"]["sources"]["items"]}
    assert sources["public-announcement"]["url"] == "https://static.cninfo.com.cn/finalpage/notice.PDF"


def test_ts_code_is_canonicalized_and_malformed_inputs_are_rejected(api_client, api_repository) -> None:
    _seed_stock(api_repository)

    lowercase = api_client.get("/api/v1/stocks/600519.sh/workbench")
    malformed_workbench = api_client.get("/api/v1/stocks/not-a-code/workbench")
    malformed_history = api_client.get("/api/v1/research-runs", params={"ts_code": "600519"})

    assert lowercase.status_code == 200
    assert lowercase.json()["data"]["identity"]["ts_code"] == CODE
    assert malformed_workbench.status_code == 422
    assert malformed_workbench.json()["error"] == {"code": "request_rejected", "message": "请求未被接受"}
    assert malformed_history.status_code == 422


def test_ts_code_accepts_lowercase_bj_for_workbench_and_research_filter(api_client, api_repository) -> None:
    from finscope.data import Security

    api_repository.upsert_securities([Security(ts_code="430047.BJ", name="北交所样本")])

    workbench = api_client.get("/api/v1/stocks/430047.bj/workbench")
    history = api_client.get("/api/v1/research-runs", params={"ts_code": "430047.bj"})

    assert workbench.status_code == 200
    assert workbench.json()["data"]["identity"]["ts_code"] == "430047.BJ"
    assert history.status_code == 200


def test_workbench_resolves_historical_string_factor_source_id(api_client, api_repository) -> None:
    _seed_stock(api_repository)
    api_repository.upsert_sources([SourceReference(
        source_id="legacy-factor-source", source_type="financial", title="历史因子来源", published_at=AS_OF,
    )])
    existing = api_repository.list_latest_scorecards()[0]
    legacy = existing.model_copy(update={
        "source_ids": (),
        "factor_details": {"technical": {"source_ids": "legacy-factor-source"}},
    })
    api_repository.save_scorecards([legacy])

    response = api_client.get(f"/api/v1/stocks/{CODE}/workbench")

    assert response.status_code == 200
    assert [item["source_id"] for item in response.json()["data"]["sources"]["items"]] == ["market-cache", "legacy-factor-source"]


def test_health_uses_concrete_typed_envelope_in_openapi(api_client) -> None:
    document = api_client.get("/openapi.json").json()
    components = document["components"]["schemas"]
    health_response = api_client.get("/api/v1/operations/health")

    assert "HealthDTO" in components
    assert {"schema_ready", "daily_bar_count", "latest_cache_at", "state", "app_version"}.issubset(
        components["HealthDTO"]["properties"]
    )
    assert health_response.status_code == 200
    assert "data" in health_response.json()
