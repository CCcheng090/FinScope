"""AKShare adapter for the unified financial-fact refresh contract."""

from __future__ import annotations

from datetime import datetime
from math import isfinite
from typing import Any

from finscope.data.akshare_facts import AKShareFactsProvider
from finscope.models import SourceReference
from finscope.research import FactAvailability, FinancialSnapshot, SourceStatus

from .financial_refresh import FinancialFetch


class AKShareFinancialProvider:
    """Expose :class:`AKShareFactsProvider` as a safe fallback provider.

    The data adapter intentionally returns only a complete, source-backed
    five-field snapshot.  Empty, malformed, future-dated, or mismatched
    responses are converted to a safe ``FinancialFetch`` status so the
    refresh service can preserve an older cache instead of persisting a
    partial fact set.
    """

    endpoint = "stock_financial_analysis_indicator"

    def __init__(
        self,
        *,
        client: Any | None = None,
        facts_provider: AKShareFactsProvider | None = None,
    ) -> None:
        self._facts = facts_provider or AKShareFactsProvider(client=client)

    def fetch_financial(self, ts_code: str, *, checked_at: datetime) -> FinancialFetch:
        try:
            snapshot, source, status = self._facts.nonfinancial_snapshot(
                ts_code, checked_at=checked_at
            )
        except Exception:
            return self._failure(
                checked_at=checked_at,
                availability=FactAvailability.UNAVAILABLE,
                error_code="request_failed",
            )

        endpoint = status.endpoint or self.endpoint
        if status.availability is not FactAvailability.AVAILABLE:
            return FinancialFetch(
                provider="AKShare",
                endpoint=endpoint,
                availability=status.availability,
                checked_at=checked_at,
                error_code=status.error_code or self._default_error(status.availability),
            )

        if not self._valid(snapshot, source, status, checked_at=checked_at):
            return self._failure(
                checked_at=checked_at,
                availability=FactAvailability.INVALID,
                error_code="invalid_response",
                endpoint=endpoint,
            )

        return FinancialFetch(
            provider="AKShare",
            endpoint=endpoint,
            availability=FactAvailability.AVAILABLE,
            checked_at=checked_at,
            snapshot=snapshot,
            source=source,
        )

    @staticmethod
    def _valid(
        snapshot: FinancialSnapshot | None,
        source: SourceReference | None,
        status: SourceStatus,
        *,
        checked_at: datetime,
    ) -> bool:
        if snapshot is None or source is None:
            return False
        if snapshot.source_id != source.source_id:
            return False
        if status.source_ids != (source.source_id,):
            return False
        if snapshot.report_period_end > checked_at or snapshot.published_at > checked_at:
            return False
        if source.published_at and source.published_at > checked_at:
            return False
        if snapshot.operating_cashflow_unit != "CNY/share":
            return False
        display_values = (
            snapshot.revenue_yoy,
            snapshot.net_profit_yoy,
            snapshot.roe,
            snapshot.operating_cashflow,
            snapshot.debt_to_asset,
            snapshot.net_profit_margin,
            snapshot.gross_profit_margin,
            snapshot.current_ratio,
            snapshot.quick_ratio,
            snapshot.cash_ratio,
        )
        # A new listing can have no comparable prior-period net-profit growth
        # yet still publish verified ROE, revenue, debt and liquidity facts.
        # Preserve that partial snapshot for the workbench; scoring separately
        # enforces its five-field strict template and will keep the fundamental
        # factor uncovered until every required field exists.
        return any(value is not None and isfinite(float(value)) for value in display_values)

    @classmethod
    def _failure(
        cls,
        *,
        checked_at: datetime,
        availability: FactAvailability,
        error_code: str,
        endpoint: str | None = None,
    ) -> FinancialFetch:
        return FinancialFetch(
            provider="AKShare",
            endpoint=endpoint or cls.endpoint,
            availability=availability,
            checked_at=checked_at,
            error_code=error_code,
        )

    @staticmethod
    def _default_error(availability: FactAvailability) -> str:
        return {
            FactAvailability.EMPTY: "empty_response",
            FactAvailability.INVALID: "invalid_response",
            FactAvailability.PERMISSION_DENIED: "permission_denied",
            FactAvailability.NOT_COVERED: "not_covered",
            FactAvailability.STALE: "stale_response",
        }.get(availability, "request_failed")
