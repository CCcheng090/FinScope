from __future__ import annotations

from datetime import datetime

from finscope.models import SourceReference
from finscope.research import FactAvailability, FinancialSnapshot
from finscope.services import FinancialFetch, FinancialRefreshService
from finscope.storage import SQLiteRepository


NOW = datetime(2026, 7, 25)
CODE = "600519.SH"


def successful_fetch(provider: str) -> FinancialFetch:
    source_id = f"{provider.lower()}-financial-1"
    source = SourceReference(source_id=source_id, source_type="financial", title=provider, published_at=NOW)
    snapshot = FinancialSnapshot(
        report_period_end=datetime(2026, 6, 30), published_at=NOW, source_id=source_id,
        revenue_yoy=15, net_profit_yoy=18, roe=12, operating_cashflow=3.5, debt_to_asset=45,
    )
    return FinancialFetch(provider, "financial", FactAvailability.AVAILABLE, NOW, snapshot, source)


def partially_successful_fetch(provider: str) -> FinancialFetch:
    complete = successful_fetch(provider)
    assert complete.snapshot is not None
    return FinancialFetch(
        provider,
        "financial",
        FactAvailability.AVAILABLE,
        NOW,
        complete.snapshot.model_copy(update={"net_profit_yoy": None}),
        complete.source,
    )


class Provider:
    def __init__(self, result: FinancialFetch) -> None:
        self.result, self.calls = result, 0

    def fetch_financial(self, ts_code: str, *, checked_at: datetime) -> FinancialFetch:
        self.calls += 1
        return self.result


def test_primary_success_does_not_call_fallback_and_persists_source(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "primary.sqlite3")
    primary, fallback = Provider(successful_fetch("Tushare")), Provider(successful_fetch("AKShare"))

    result = FinancialRefreshService(repo, primary, fallback).refresh(CODE, checked_at=NOW)

    assert result.used_provider == "Tushare"
    assert result.cache_state == "refreshed"
    assert primary.calls == 1 and fallback.calls == 0
    assert repo.get_financial_snapshot(CODE) == successful_fetch("Tushare").snapshot
    assert repo.get_sources(["tushare-financial-1"])[0].title == "Tushare"


def test_primary_failure_falls_back_and_keeps_safe_failure_status(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "fallback.sqlite3")
    primary = Provider(FinancialFetch("Tushare", "fina_indicator", FactAvailability.PERMISSION_DENIED, NOW, error_code="permission_denied"))
    fallback = Provider(successful_fetch("AKShare"))

    result = FinancialRefreshService(repo, primary, fallback).refresh(CODE, checked_at=NOW)

    assert result.used_provider == "AKShare"
    assert primary.calls == fallback.calls == 1
    statuses = repo.list_source_statuses(CODE)
    assert {item.provider for item in statuses} == {"Tushare", "AKShare"}
    assert next(item for item in statuses if item.provider == "Tushare").source_ids == ()


def test_partial_source_backed_financial_snapshot_is_saved_for_workbench_display(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "partial.sqlite3")
    primary = Provider(partially_successful_fetch("AKShare"))
    fallback = Provider(FinancialFetch("Tushare", "financial", FactAvailability.UNAVAILABLE, NOW, error_code="request_failed"))

    result = FinancialRefreshService(repo, primary, fallback).refresh(CODE, checked_at=NOW)

    assert result.used_provider == "AKShare"
    assert result.cache_state == "refreshed"
    assert fallback.calls == 0
    saved = repo.get_financial_snapshot(CODE)
    assert saved is not None
    assert saved.net_profit_yoy is None
    assert saved.revenue_yoy == 15


def test_dual_failure_preserves_existing_cache_and_marks_staleness(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "cache.sqlite3")
    initial = Provider(successful_fetch("Tushare"))
    FinancialRefreshService(repo, initial, Provider(successful_fetch("AKShare"))).refresh(CODE, checked_at=NOW)
    failed = FinancialFetch("Tushare", "fina_indicator", FactAvailability.EMPTY, NOW, error_code="empty_response")
    fallback_failed = FinancialFetch("AKShare", "financial", FactAvailability.UNAVAILABLE, NOW, error_code="request_failed")

    result = FinancialRefreshService(repo, Provider(failed), Provider(fallback_failed)).refresh(CODE, checked_at=datetime(2027, 1, 1))

    assert result.used_provider is None
    assert result.cache_state == "stale_cache"
    assert repo.get_financial_snapshot(CODE).source_id == "tushare-financial-1"
