"""Explicit AKShare intraday refresh service with SQLite-only reads elsewhere."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite
from typing import Any

from finscope.data.models import IntradayBar
from finscope.models import SourceReference
from finscope.storage import SQLiteRepository


@dataclass(frozen=True, slots=True)
class IntradayRefreshOutcome:
    state: str
    error_code: str | None = None
    bars_written: int = 0
    session_date: date | None = None


class IntradayRefreshService:
    periods = {"1", "5", "15", "30", "60"}

    def __init__(self, repository: SQLiteRepository, *, client: Any | None = None) -> None:
        self.repository = repository
        self.client = client

    def refresh(self, ts_code: str, *, period: str, session_date: date | None = None) -> IntradayRefreshOutcome:
        if period not in self.periods:
            return IntradayRefreshOutcome("unavailable", "invalid_period")
        target_day = session_date or date.today()
        try:
            self.repository.get_intraday_bars(ts_code, period=period, session_date=target_day)
        except KeyError:
            return IntradayRefreshOutcome("unavailable", "watchlist_stock_not_found")
        try:
            try:
                frame = self._client().stock_zh_a_hist_min_em(
                    symbol=ts_code[:6], period=period,
                    start_date=f"{target_day.isoformat()} 09:30:00", end_date=f"{target_day.isoformat()} 15:00:00", adjust="",
                )
                bars, sources = self._normalize(frame, ts_code=ts_code, period=period, session_date=target_day)
            except Exception:
                fallback = self._client().stock_zh_a_minute(
                    symbol=f"{ts_code[-2:].lower()}{ts_code[:6]}", period=period, adjust="",
                )
                bars, sources = self._normalize_sina(
                    fallback, ts_code=ts_code, period=period, session_date=session_date,
                )
            if not bars:
                raise ValueError("provider_empty_response")
            self.repository.upsert_sources(sources)
            written = self.repository.replace_intraday_bars(bars, checked_at=datetime.now())
        except Exception:
            self.repository.record_intraday_cache_failure(
                ts_code, period=period, session_date=target_day, checked_at=datetime.now(), error_code="provider_request_failed",
            )
            return IntradayRefreshOutcome("unavailable", "provider_request_failed")
        return IntradayRefreshOutcome("available", bars_written=written, session_date=bars[-1].traded_at.date())

    def _client(self) -> Any:
        if self.client is not None:
            return self.client
        import akshare
        self.client = akshare
        return self.client

    @staticmethod
    def _normalize(frame: Any, *, ts_code: str, period: str, session_date: date) -> tuple[list[IntradayBar], list[SourceReference]]:
        required = {"时间", "开盘", "最高", "最低", "收盘", "成交量"}
        if not hasattr(frame, "columns") or not hasattr(frame, "to_dict") or not required.issubset(set(frame.columns)):
            raise ValueError("provider_invalid_response")
        bars: list[IntradayBar] = []
        sources: list[SourceReference] = []
        for row in frame.to_dict("records"):
            traded_at = datetime.fromisoformat(str(row["时间"])[:19])
            if traded_at.date() != session_date:
                continue
            values = {key: float(row[key]) for key in ("开盘", "最高", "最低", "收盘", "成交量")}
            if not all(isfinite(value) for value in values.values()):
                raise ValueError("provider_invalid_response")
            source_id = f"akshare-intraday-{ts_code}-{period}-{traded_at:%Y%m%d%H%M}"
            sources.append(SourceReference(
                source_id=source_id, source_type="market", published_at=traded_at,
                title=f"AKShare {period}分钟行情 {ts_code} · {traded_at:%Y-%m-%d %H:%M}",
                excerpt=f"开盘 {values['开盘']:g}，最高 {values['最高']:g}，最低 {values['最低']:g}，收盘 {values['收盘']:g}，成交量 {values['成交量']:g} 手。",
            ))
            bars.append(IntradayBar(
                ts_code=ts_code, period=period, traded_at=traded_at, open=values["开盘"], high=values["最高"],
                low=values["最低"], close=values["收盘"], volume=values["成交量"], source_id=source_id,
            ))
        bars.sort(key=lambda item: item.traded_at)
        return bars, sources

    @staticmethod
    def _normalize_sina(
        frame: Any, *, ts_code: str, period: str, session_date: date | None,
    ) -> tuple[list[IntradayBar], list[SourceReference]]:
        required = {"day", "open", "high", "low", "close", "volume"}
        if not hasattr(frame, "columns") or not hasattr(frame, "to_dict") or not required.issubset(set(frame.columns)):
            raise ValueError("provider_invalid_response")
        records = []
        for row in frame.to_dict("records"):
            traded_at = datetime.fromisoformat(str(row["day"])[:19])
            values = {key: float(row[key]) for key in ("open", "high", "low", "close", "volume")}
            if not all(isfinite(value) for value in values.values()):
                raise ValueError("provider_invalid_response")
            records.append((traded_at, values))
        if not records:
            return [], []
        chosen_day = session_date or max(item[0].date() for item in records)
        bars: list[IntradayBar] = []
        sources: list[SourceReference] = []
        for traded_at, values in records:
            if traded_at.date() != chosen_day:
                continue
            source_id = f"akshare-intraday-sina-{ts_code}-{period}-{traded_at:%Y%m%d%H%M}"
            sources.append(SourceReference(
                source_id=source_id, source_type="market", published_at=traded_at,
                title=f"AKShare 新浪 {period}分钟行情 {ts_code} · {traded_at:%Y-%m-%d %H:%M}",
                excerpt=f"开盘 {values['open']:g}，最高 {values['high']:g}，最低 {values['low']:g}，收盘 {values['close']:g}，成交量 {values['volume']:g} 手。",
            ))
            bars.append(IntradayBar(
                ts_code=ts_code, period=period, traded_at=traded_at, open=values["open"], high=values["high"],
                low=values["low"], close=values["close"], volume=values["volume"], source_id=source_id,
            ))
        bars.sort(key=lambda item: item.traded_at)
        return bars, sources
