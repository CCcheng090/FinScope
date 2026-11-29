"""Explicit primary/fallback routing for market data providers."""

from __future__ import annotations

from collections.abc import Sequence

from finscope.models import SourceReference

from .models import DailyBar, Security
from .provider import DataProvider


class FallbackMarketDataError(RuntimeError):
    """Both configured market sources failed to provide usable daily data."""


class FallbackMarketProvider:
    """Use the primary provider first, then a clearly labelled fallback.

    Empty daily data is not treated as a successful primary response: the
    fallback is tried.  If both sources are unavailable, callers receive one
    non-sensitive error instead of silently receiving demonstration data.
    """

    def __init__(self, primary: DataProvider, fallback: DataProvider) -> None:
        self.primary = primary
        self.fallback = fallback
        self._daily_origin: dict[str, DataProvider] = {}

    def list_securities(self) -> list[Security]:
        try:
            securities = self.primary.list_securities()
            if securities:
                return securities
        except Exception:
            pass
        try:
            securities = self.fallback.list_securities()
            if securities:
                return securities
        except Exception as exc:
            raise FallbackMarketDataError(
                "Both market sources are unavailable for the security list."
            ) from exc
        raise FallbackMarketDataError("Both market sources returned an empty security list.")

    def get_daily_bars(self, ts_code: str, *, limit: int | None = None) -> list[DailyBar]:
        try:
            bars = self.primary.get_daily_bars(ts_code, limit=limit)
            if bars:
                self._daily_origin[ts_code] = self.primary
                return bars
        except Exception:
            pass
        try:
            bars = self.fallback.get_daily_bars(ts_code, limit=limit)
            if bars:
                self._daily_origin[ts_code] = self.fallback
                return bars
        except Exception as exc:
            raise FallbackMarketDataError(
                "Tushare and AKShare are both unavailable for daily market data."
            ) from exc
        raise FallbackMarketDataError(
            "Tushare and AKShare returned no daily market data for this symbol."
        )

    def get_sources(self, source_ids: Sequence[str] | None = None) -> list[SourceReference]:
        if source_ids is None:
            sources: list[SourceReference] = []
            for provider in (self.primary, self.fallback):
                try:
                    sources.extend(provider.get_sources())
                except Exception:
                    continue
            return sources
        primary_ids = [item for item in source_ids if item.startswith("tushare-")]
        fallback_ids = [item for item in source_ids if item.startswith("akshare-")]
        unknown = [item for item in source_ids if item not in {*primary_ids, *fallback_ids}]
        if unknown:
            # Custom providers used in tests may not follow the standard ID prefix.
            for provider in (self.primary, self.fallback):
                try:
                    return provider.get_sources(source_ids)
                except Exception:
                    continue
            raise KeyError(f"unknown source IDs: {', '.join(unknown)}")
        sources: list[SourceReference] = []
        try:
            if primary_ids:
                sources.extend(self.primary.get_sources(primary_ids))
            if fallback_ids:
                sources.extend(self.fallback.get_sources(fallback_ids))
        except Exception as exc:
            raise FallbackMarketDataError("Unable to resolve market-data sources.") from exc
        return sources

    def source_for(self, ts_code: str) -> str | None:
        """Return the most recently successful source name for a symbol."""

        provider = self._daily_origin.get(ts_code)
        if provider is self.primary:
            return "Tushare"
        if provider is self.fallback:
            return "AKShare"
        return None
