"""AKShare-backed fallback provider for A-share daily bars.

The module has no import-time network request and imports :mod:`akshare` only
when a real request is made.  This keeps the normal cache-backed UI fast and
makes the provider testable with a tiny injected client.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any

from finscope.models import SourceReference

from .models import DailyBar, Security


class AKShareProviderError(RuntimeError):
    """Base error for a failed AKShare operation safe to show in the UI."""


class AKShareDataError(AKShareProviderError):
    """Raised for unavailable SDK, network, or malformed AKShare data."""


def _normalise_api_date(value: str | date | datetime | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d")
    if isinstance(value, date):
        return value.strftime("%Y%m%d")
    if isinstance(value, str):
        try:
            return datetime.strptime(value, "%Y%m%d").strftime("%Y%m%d")
        except ValueError as exc:
            raise ValueError("dates must use YYYYMMDD format") from exc
    raise TypeError("dates must be a date, datetime, YYYYMMDD string, or None")


def _format_volume_lots(value: float) -> str:
    return f"{value:,.2f}".rstrip("0").rstrip(".")


class AKShareProvider:
    """Read A-share daily bars from ``ak.stock_zh_a_hist``.

    AKShare returns A-share daily ``成交量`` in lots (手), matching the
    ``DailyBar.volume`` convention already used by Tushare in FinScope.
    A locally named watchlist avoids a full-market directory request.
    """

    def __init__(
        self,
        *,
        client: Any | None = None,
        watchlist: Iterable[str | Security] | None = None,
        start_date: str | date | datetime | None = None,
        end_date: str | date | datetime | None = None,
        lookback_days: int = 60,
    ) -> None:
        if lookback_days < 60:
            raise ValueError("lookback_days must be at least 60 calendar days")
        configured_watchlist = list(watchlist or ())
        supplied_securities = [item for item in configured_watchlist if isinstance(item, Security)]
        supplied_codes = [item.ts_code if isinstance(item, Security) else item for item in configured_watchlist]
        if not all(isinstance(code, str) for code in supplied_codes):
            raise TypeError("watchlist entries must be stock codes or Security objects")
        self._watchlist = tuple(dict.fromkeys(supplied_codes))
        self._local_securities = (
            {item.ts_code: item for item in supplied_securities}
            if len(supplied_securities) == len(self._watchlist)
            else None
        )
        self._client = client
        self._end_date = _normalise_api_date(end_date)
        self._start_date = _normalise_api_date(start_date)
        if self._start_date is None:
            window_end = (
                datetime.strptime(self._end_date, "%Y%m%d").date()
                if self._end_date else date.today()
            )
            self._start_date = (window_end - timedelta(days=lookback_days)).strftime("%Y%m%d")
        if self._start_date and self._end_date and self._start_date > self._end_date:
            raise ValueError("start_date must not be after end_date")
        self._sources: dict[str, SourceReference] = {}

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            import akshare

            self._client = akshare
            return self._client
        except Exception as exc:  # pragma: no cover - local installation dependent
            raise AKShareDataError(
                "AKShare is unavailable. Install the configured dependency and retry."
            ) from exc

    def list_securities(self) -> list[Security]:
        if self._local_securities is not None:
            return [self._local_securities[code] for code in self._watchlist]
        raise AKShareDataError(
            "AKShare fallback requires a locally named watchlist; it does not refresh the stock directory."
        )

    @staticmethod
    def _records(frame: Any) -> list[dict[str, Any]]:
        try:
            columns = set(frame.columns)
            records = frame.to_dict("records")
        except (AttributeError, TypeError, ValueError) as exc:
            raise AKShareDataError("AKShare daily returned an invalid table") from exc
        required = {"日期", "开盘", "最高", "最低", "收盘", "成交量"}
        missing = required - columns
        if missing:
            raise AKShareDataError(
                "AKShare daily response is missing required columns: "
                + ", ".join(sorted(missing))
            )
        return records

    def get_daily_bars(self, ts_code: str, *, limit: int | None = None) -> list[DailyBar]:
        if limit is not None and limit < 1:
            raise ValueError("limit must be a positive integer")
        if self._watchlist and ts_code not in self._watchlist:
            raise KeyError(f"unknown security outside configured watchlist: {ts_code}")
        if not ts_code.endswith((".SZ", ".SH", ".BJ")) or len(ts_code) != 9:
            raise KeyError(f"invalid A-share code: {ts_code}")
        try:
            frame = self._get_client().stock_zh_a_hist(
                symbol=ts_code[:6],
                period="daily",
                start_date=self._start_date or "",
                end_date=self._end_date or "",
                adjust="",
            )
        except AKShareProviderError:
            raise
        except Exception as exc:
            raise AKShareDataError(
                "AKShare daily request failed. Check network and the upstream service."
            ) from exc

        bars: list[DailyBar] = []
        try:
            for row in self._records(frame):
                traded_at = datetime.combine(
                    datetime.fromisoformat(str(row["日期"])[:10]).date(), time.min
                )
                volume_lots = float(row["成交量"])
                date_token = traded_at.strftime("%Y%m%d")
                source_id = f"akshare-daily-{ts_code}-{date_token}"
                self._sources[source_id] = SourceReference(
                    source_id=source_id,
                    source_type="market",
                    title=f"AKShare 日线行情 {ts_code} · {date_token}",
                    published_at=traded_at,
                    excerpt=(
                        f"开盘 {float(row['开盘']):g}，最高 {float(row['最高']):g}，"
                        f"最低 {float(row['最低']):g}，收盘 {float(row['收盘']):g}，"
                        f"成交量 {_format_volume_lots(volume_lots)} 手。"
                    ),
                )
                bars.append(DailyBar(
                    ts_code=ts_code, traded_at=traded_at,
                    open=float(row["开盘"]), high=float(row["最高"]),
                    low=float(row["最低"]), close=float(row["收盘"]),
                    volume=volume_lots, source_id=source_id,
                ))
        except (KeyError, TypeError, ValueError) as exc:
            raise AKShareDataError("AKShare daily contains invalid market-bar data") from exc
        bars.sort(key=lambda item: item.traded_at)
        return list(bars[-limit:] if limit is not None else bars)

    def get_sources(self, source_ids: Sequence[str] | None = None) -> list[SourceReference]:
        if source_ids is None:
            return list(self._sources.values())
        missing = [source_id for source_id in source_ids if source_id not in self._sources]
        if missing:
            raise KeyError(f"unknown source IDs: {', '.join(missing)}")
        return [self._sources[source_id] for source_id in source_ids]
