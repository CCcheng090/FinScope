"""Public protocol implemented by market data providers."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol, runtime_checkable

from finscope.models import SourceReference

from .models import DailyBar, Security


@runtime_checkable
class DataProvider(Protocol):
    """Minimal read-only interface required by deterministic signal detectors."""

    def list_securities(self) -> list[Security]:
        """Return the configured watchlist."""

    def get_daily_bars(
        self, ts_code: str, *, limit: int | None = None
    ) -> list[DailyBar]:
        """Return bars in chronological order, optionally keeping the latest N."""

    def get_sources(
        self, source_ids: Sequence[str] | None = None
    ) -> list[SourceReference]:
        """Return all sources or only the requested source IDs."""
