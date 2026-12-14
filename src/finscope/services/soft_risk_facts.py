"""Explicit-refresh adapters for auditable soft-risk coverage facts.

The records in this module deliberately describe coverage only.  They must
not create a deterministic score deduction until a separate, reviewed risk
policy defines reproducible severity thresholds.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from finscope.models import SourceReference
from finscope.research import FactAvailability, FactDomain, SourceStatus


def _run_bounded(fn: Any, timeout_seconds: float = 10.0) -> Any:
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="finscope-soft-risk")
    future = pool.submit(fn)
    try:
        return future.result(timeout=timeout_seconds)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


@dataclass(frozen=True, slots=True)
class SoftRiskFacts:
    """Persistable soft-risk query evidence for a single security."""

    sources: tuple[SourceReference, ...]
    statuses: tuple[SourceStatus, ...]


class SoftRiskFactsProvider:
    """Fetch the three currently usable soft-risk coverage sources."""

    def __init__(
        self, *, tushare_client: Any | None, akshare_module: Any, timeout_seconds: float = 10.0,
    ) -> None:
        self._tushare_client = tushare_client
        self._akshare = akshare_module
        self._timeout_seconds = timeout_seconds

    def fetch(self, ts_code: str, *, checked_at: datetime | None = None) -> SoftRiskFacts:
        now = checked_at or datetime.now()
        symbol = ts_code.split(".", maxsplit=1)[0]
        tasks = (
            lambda: self._fetch_akshare(
                ts_code=ts_code,
                now=now,
                endpoint="individual_pledge",
                name="股权质押",
                loader=lambda: self._akshare.stock_gpzy_individual_pledge_ratio_detail_em(
                    symbol=symbol
                ),
            ),
            lambda: self._fetch_akshare(
                ts_code=ts_code,
                now=now,
                endpoint="shareholder_change",
                name="股东变动",
                loader=lambda: self._akshare.stock_shareholder_change_ths(symbol=symbol),
            ),
            lambda: self._fetch_share_float(ts_code=ts_code, now=now),
        )
        pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="finscope-soft-risk")
        futures = [pool.submit(task) for task in tasks]
        results = []
        endpoints = (("AKShare", "individual_pledge"), ("AKShare", "shareholder_change"), ("AKShare", "share_float"))
        try:
            for (provider_name, ep), future in zip(endpoints, futures):
                try:
                    results.append(future.result(timeout=self._timeout_seconds))
                except Exception:
                    results.append((None, self._unavailable_status(ts_code, now, provider_name, ep)))
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        return SoftRiskFacts(
            sources=tuple(item[0] for item in results if item[0] is not None),
            statuses=tuple(item[1] for item in results),
        )

    def _fetch_akshare(
        self, *, ts_code: str, now: datetime, endpoint: str, name: str, loader: Any,
    ) -> tuple[SourceReference | None, SourceStatus]:
        try:
            rows = loader()
        except Exception:
            return None, self._unavailable_status(ts_code, now, "AKShare", endpoint)
        return self._success_or_empty(
            ts_code=ts_code,
            now=now,
            provider="AKShare",
            endpoint=endpoint,
            name=name,
            count=len(rows),
        )

    def _fetch_share_float(
        self, *, ts_code: str, now: datetime,
    ) -> tuple[SourceReference | None, SourceStatus]:
        if self._tushare_client is None:
            return self._fetch_unlock_fallback(ts_code=ts_code, now=now)
        try:
            rows = self._tushare_client.share_float(ts_code=ts_code)
        except Exception:
            return self._fetch_unlock_fallback(ts_code=ts_code, now=now)
        return self._success_or_empty(
            ts_code=ts_code,
            now=now,
            provider="TuShare",
            endpoint="share_float",
            name="限售解禁",
            count=len(rows),
        )

    def _fetch_unlock_fallback(
        self, *, ts_code: str, now: datetime,
    ) -> tuple[SourceReference | None, SourceStatus]:
        """Use AKShare's per-stock unlock queue when TuShare is unavailable."""

        symbol = ts_code.split(".", maxsplit=1)[0]
        return self._fetch_akshare(
            ts_code=ts_code,
            now=now,
            endpoint="share_float",
            name="限售解禁",
            loader=lambda: self._akshare.stock_restricted_release_queue_sina(symbol=symbol),
        )

    @staticmethod
    def _unavailable_status(
        ts_code: str, now: datetime, provider: str, endpoint: str,
    ) -> SourceStatus:
        return SourceStatus(
            ts_code=ts_code,
            domain=FactDomain.EVENT,
            provider=provider,
            endpoint=endpoint,
            availability=FactAvailability.UNAVAILABLE,
            checked_at=now,
            error_code="request_failed",
        )

    @staticmethod
    def _success_or_empty(
        *, ts_code: str, now: datetime, provider: str, endpoint: str, name: str, count: int,
    ) -> tuple[SourceReference | None, SourceStatus]:
        if count <= 0:
            return None, SourceStatus(
                ts_code=ts_code,
                domain=FactDomain.EVENT,
                provider=provider,
                endpoint=endpoint,
                availability=FactAvailability.EMPTY,
                checked_at=now,
            )
        source_id = f"{provider.lower()}-{endpoint}-{ts_code}-{now:%Y%m%d%H%M%S}"
        source = SourceReference(
            source_id=source_id,
            source_type="announcement",
            title=f"{provider} {name}核查 {ts_code}",
            published_at=now,
            excerpt=f"本次查询返回 {count} 条{name}记录；仅用于软风险覆盖核查，尚未作为评分扣分依据。",
        )
        return source, SourceStatus(
            ts_code=ts_code,
            domain=FactDomain.EVENT,
            provider=provider,
            endpoint=endpoint,
            availability=FactAvailability.AVAILABLE,
            checked_at=now,
            as_of=now,
            source_ids=(source_id,),
        )
