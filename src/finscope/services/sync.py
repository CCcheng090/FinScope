"""Synchronize a market-data provider into the local SQLite cache."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol, Sequence

from finscope.data.models import DailyBar, Security
from finscope.models import SourceReference
from finscope.storage import SQLiteRepository, SyncRun


class CompatibleProvider(Protocol):
    """The read operations required to make a provider cacheable."""

    def list_securities(self) -> list[Security]: ...

    def get_daily_bars(self, ts_code: str, *, limit: int | None = None) -> list[DailyBar]: ...

    def get_sources(
        self, source_ids: Sequence[str] | None = None
    ) -> list[SourceReference]: ...


@dataclass(frozen=True, slots=True)
class SyncResult:
    """A non-sensitive summary returned to the caller after synchronization."""

    run: SyncRun
    securities_written: int = 0
    bars_written: int = 0
    sources_written: int = 0


class SyncService:
    """Copy a selected provider snapshot to SQLite and record its outcome."""

    def __init__(self, provider: CompatibleProvider, repository: SQLiteRepository) -> None:
        self.provider = provider
        self.repository = repository

    def sync(
        self,
        symbols: Sequence[str] | None = None,
        *,
        securities: Sequence[Security] | None = None,
        start_date: date | datetime | str | None = None,
        end_date: date | datetime | str | None = None,
    ) -> SyncResult:
        """Synchronize selected symbols, filtering the inclusive local date range.

        Providers retain control over fetching.  The date range is applied locally so
        both the offline provider and the real Tushare provider share this service.
        Raw errors are intentionally not persisted or returned.
        """

        start = self._normalise_date(start_date)
        end = self._normalise_date(end_date)
        if start and end and start > end:
            raise ValueError("start_date cannot be after end_date")

        provider_name = type(self.provider).__name__
        try:
            if securities is not None:
                available = {item.ts_code: item for item in securities}
                if len(available) != len(securities):
                    raise ValueError("provided securities must have unique stock codes")
                selected = list(symbols) if symbols is not None else list(available)
                missing = [symbol for symbol in selected if symbol not in available]
                if missing:
                    raise KeyError("requested symbols are not available from local watchlist")
            else:
                available = {item.ts_code: item for item in self.provider.list_securities()}
                selected = list(symbols) if symbols is not None else list(available)
                missing = [symbol for symbol in selected if symbol not in available]
                if missing:
                    raise KeyError("requested symbols are not available from provider")
        except Exception as exc:
            run = self.repository.start_sync_run(
                symbols=list(symbols or ()),
                start_date=start,
                end_date=end,
                provider_name=provider_name,
            )
            failed = self.repository.finish_sync_run(
                run.run_id, error_code=self._error_code(exc)
            )
            return SyncResult(run=failed)

        run = self.repository.start_sync_run(
            symbols=selected,
            start_date=start,
            end_date=end,
            provider_name=provider_name,
        )
        try:
            selected_securities = [available[symbol] for symbol in selected]
            bars = self._collect_bars(selected, start=start, end=end)
            source_ids = list(dict.fromkeys(bar.source_id for bar in bars))
            sources = self.provider.get_sources(source_ids) if source_ids else []

            securities_written = self.repository.upsert_securities(selected_securities)
            sources_written = self.repository.upsert_sources(sources)
            bars_written = self.repository.upsert_daily_bars(bars)
            completed = self.repository.finish_sync_run(run.run_id)
            return SyncResult(
                run=completed,
                securities_written=securities_written,
                bars_written=bars_written,
                sources_written=sources_written,
            )
        except Exception as exc:
            failed = self.repository.finish_sync_run(
                run.run_id, error_code=self._error_code(exc)
            )
            return SyncResult(run=failed)

    def _collect_bars(
        self, symbols: Sequence[str], *, start: str | None, end: str | None
    ) -> list[DailyBar]:
        records: list[DailyBar] = []
        for symbol in symbols:
            symbol_records: list[DailyBar] = []
            for bar in self.provider.get_daily_bars(symbol):
                traded_date = bar.traded_at.date().isoformat()
                if start and traded_date < start:
                    continue
                if end and traded_date > end:
                    continue
                symbol_records.append(bar)
            if not symbol_records:
                # An empty table is a valid-looking provider response, but it
                # cannot produce a usable cache or research result.  Treat it
                # as data unavailable before any repository writes occur.
                raise KeyError(f"no daily bars available for {symbol} in requested range")
            records.extend(symbol_records)
        return records

    @staticmethod
    def _normalise_date(value: date | datetime | str | None) -> str | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return value.date().isoformat()
        if isinstance(value, date):
            return value.isoformat()
        try:
            return date.fromisoformat(value).isoformat()
        except (TypeError, ValueError) as exc:
            raise ValueError("dates must use ISO format YYYY-MM-DD") from exc

    @staticmethod
    def _error_code(exc: Exception) -> str:
        """Return a stable error category without retaining provider error text."""

        if isinstance(exc, KeyError):
            return "provider_data_unavailable"
        if isinstance(exc, ValueError):
            return "invalid_provider_data"
        return "provider_request_failed"
