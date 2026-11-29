from __future__ import annotations

from datetime import datetime

import pytest

from finscope.models import SourceReference
from finscope.research import (
    FactAvailability,
    FactDomain,
    HardRiskCheck,
    RiskCheckStatus,
    RiskSnapshot,
    SourceStatus,
    ValuationSnapshot,
    VerifiedEvent,
)
from finscope.storage import SQLiteRepository


AS_OF = datetime(2026, 7, 25, 18, 0)
CODE = "600519.SH"


def source(source_id: str) -> SourceReference:
    return SourceReference(
        source_id=source_id, source_type="announcement", title=source_id,
        published_at=AS_OF, excerpt="可核验的测试来源",
    )


def test_p1_facts_persist_with_resolvable_sources_after_reopen(tmp_path) -> None:
    path = tmp_path / "facts.sqlite3"
    repository = SQLiteRepository(path)
    sources = [source("valuation-1"), source("event-1"), source("risk-1")]
    repository.upsert_sources(sources)
    valuation = ValuationSnapshot(
        ts_code=CODE, as_of=AS_OF, source_ids=("valuation-1",), pe_ttm=20, pb=4,
        industry_name="食品饮料", industry_pe_percentile=0.35,
    )
    status = SourceStatus(
        ts_code=CODE, domain=FactDomain.VALUATION, provider="fixture", endpoint="valuation",
        availability=FactAvailability.AVAILABLE, checked_at=AS_OF, as_of=AS_OF,
        source_ids=("valuation-1",),
    )
    event = VerifiedEvent(
        event_id="event-1", ts_code=CODE, kind="announcement", title="订单公告",
        occurred_at=AS_OF, source_id="event-1", deterministic_impact="positive",
        impact_rule_version="announcement-impact-v1",
    )
    risk = RiskSnapshot(
        ts_code=CODE, as_of=AS_OF,
        checks=(HardRiskCheck(
            risk_type="st_delisting", status=RiskCheckStatus.VERIFIED_ABSENT,
            as_of=AS_OF, source_ids=("risk-1",), summary="截至检查时间未发现 ST/退市标识。",
        ),),
    )

    repository.save_valuation_snapshot(valuation)
    repository.save_source_status(status)
    assert repository.upsert_verified_events([event]) == 1
    repository.save_risk_snapshot(risk)

    reopened = SQLiteRepository(path)
    assert reopened.get_valuation_snapshot(CODE) == valuation
    assert reopened.list_source_statuses(CODE) == [status]
    assert reopened.list_verified_events(CODE) == [event]
    assert reopened.get_risk_snapshot(CODE) == risk
    assert {item.source_id for item in reopened.get_sources(["valuation-1", "event-1", "risk-1"])} == {
        "valuation-1", "event-1", "risk-1"
    }


def test_event_impact_contract_requires_an_impact_and_rule_version_together() -> None:
    event_data = {
        "event_id": "contract-1", "ts_code": CODE, "kind": "official_announcement",
        "title": "规则化公告", "occurred_at": AS_OF, "source_id": "event-1",
    }

    with pytest.raises(ValueError, match="must be provided together"):
        VerifiedEvent(**event_data, deterministic_impact="positive")
    with pytest.raises(ValueError, match="must be provided together"):
        VerifiedEvent(**event_data, impact_rule_version="announcement-impact-v1")
    with pytest.raises(ValueError, match="must not be blank"):
        VerifiedEvent(
            **event_data, deterministic_impact="positive", impact_rule_version="   "
        )


def test_legacy_event_json_remains_loadable_without_the_new_impact_contract() -> None:
    legacy_event = VerifiedEvent.model_validate_json(
        '{"event_id":"legacy-1","ts_code":"600519.SH","kind":"official_announcement",'
        '"title":"旧记录","occurred_at":"2026-07-25T18:00:00",'
        '"source_id":"event-1","severity":"positive"}'
    )

    assert legacy_event.severity == "positive"
    assert legacy_event.deterministic_impact is None
    assert legacy_event.impact_rule_version is None


def test_p1_rejects_available_fact_with_unresolvable_source(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "bad-source.sqlite3")
    valuation = ValuationSnapshot(
        ts_code=CODE, as_of=AS_OF, source_ids=("missing-source",), pe_ttm=20,
    )

    with pytest.raises(ValueError, match="missing-source"):
        repository.save_valuation_snapshot(valuation)


def test_unavailable_endpoint_status_is_persisted_without_fake_absence(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "unavailable.sqlite3")
    status = SourceStatus(
        ts_code=CODE, domain=FactDomain.FINANCIAL, provider="tushare", endpoint="fina_indicator",
        availability=FactAvailability.PERMISSION_DENIED, checked_at=AS_OF,
        error_code="permission_denied",
    )

    repository.save_source_status(status)

    restored = repository.list_source_statuses(CODE)[0]
    assert restored.availability is FactAvailability.PERMISSION_DENIED
    assert restored.source_ids == ()


def test_source_url_can_only_be_attached_to_an_existing_source(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "source-url.sqlite3")
    repository.upsert_sources([source("announcement-1")])

    assert repository.update_source_url("announcement-1", "https://static.cninfo.com.cn/finalpage/a.PDF")
    assert not repository.update_source_url("missing-source", "https://static.cninfo.com.cn/finalpage/b.PDF")
    assert str(repository.get_sources(["announcement-1"])[0].url) == "https://static.cninfo.com.cn/finalpage/a.PDF"


def test_source_url_backfill_never_overwrites_a_preexisting_link(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "source-url-existing.sqlite3")
    repository.upsert_sources([SourceReference(
        source_id="announcement-1", source_type="announcement", title="公告",
        published_at=AS_OF, url="https://example.com/original.pdf",
    )])

    assert not repository.update_source_url("announcement-1", "https://static.cninfo.com.cn/finalpage/new.PDF")
    assert str(repository.get_sources(["announcement-1"])[0].url) == "https://example.com/original.pdf"
