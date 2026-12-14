"""Tushare-first, AKShare-fallback refresh for cached financial facts."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from finscope.models import SourceReference
from finscope.research import FactAvailability, FactDomain, FinancialSnapshot, SourceStatus
from finscope.storage import SQLiteRepository


@dataclass(frozen=True, slots=True)
class FinancialFetch:
    provider: str
    endpoint: str
    availability: FactAvailability
    checked_at: datetime
    snapshot: FinancialSnapshot | None = None
    source: SourceReference | None = None
    error_code: str | None = None


class FinancialFactProvider(Protocol):
    def fetch_financial(self, ts_code: str, *, checked_at: datetime) -> FinancialFetch: ...


@dataclass(frozen=True, slots=True)
class FinancialRefreshResult:
    snapshot: FinancialSnapshot | None
    used_provider: str | None
    cache_state: str  # fresh_cache | stale_cache | none | refreshed
    attempts: tuple[SourceStatus, ...]


class FinancialRefreshService:
    def __init__(
        self,
        repository: SQLiteRepository,
        primary: FinancialFactProvider,
        fallback: FinancialFactProvider,
        *,
        extra_fallbacks: Sequence[FinancialFactProvider] = (),
    ) -> None:
        self.repository, self.primary, self.fallback = repository, primary, fallback
        self.providers: tuple[FinancialFactProvider, ...] = (primary, fallback, *extra_fallbacks)

    def refresh(self, ts_code: str, *, checked_at: datetime | None = None) -> FinancialRefreshResult:
        now = checked_at or datetime.now()
        old = self.repository.get_financial_snapshot(ts_code)
        attempts: list[SourceStatus] = []
        for provider in self.providers:
            try:
                result = provider.fetch_financial(ts_code, checked_at=now)
            except Exception:
                result = FinancialFetch(
                    type(provider).__name__, "financial", FactAvailability.UNAVAILABLE,
                    now, error_code="request_failed",
                )
            valid_success = (
                result.availability is FactAvailability.AVAILABLE
                and result.snapshot is not None
                and result.source is not None and result.snapshot.source_id == result.source.source_id
            )
            if result.availability is FactAvailability.AVAILABLE and not valid_success:
                result = FinancialFetch(
                    result.provider, result.endpoint, FactAvailability.INVALID, now,
                    error_code="invalid_response",
                )
            status = SourceStatus(
                ts_code=ts_code, domain=FactDomain.FINANCIAL, provider=result.provider,
                endpoint=result.endpoint, availability=result.availability, checked_at=now,
                as_of=result.snapshot.report_period_end if valid_success and result.snapshot else None,
                source_ids=(result.source.source_id,) if valid_success and result.source else (), error_code=result.error_code,
            )
            attempts.append(status)
            if valid_success and result.snapshot and result.source:
                self.repository.persist_financial_refresh(
                    ts_code, result.snapshot, result.source, status
                )
                return FinancialRefreshResult(result.snapshot, result.provider, "refreshed", tuple(attempts))
            self.repository.save_source_status(status)
        if old is None:
            return FinancialRefreshResult(None, None, "none", tuple(attempts))
        age = (now.date() - old.report_period_end.date()).days
        return FinancialRefreshResult(old, None, "fresh_cache" if age <= 180 else "stale_cache", tuple(attempts))
