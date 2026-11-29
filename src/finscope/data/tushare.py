"""Tushare-backed market-data provider with safe, lazy client creation.

The provider deliberately exposes the same small interface as ``DemoProvider``.
It accepts an already-created Tushare ``pro`` client for tests and for callers
that manage authentication elsewhere.  Importing this module never imports
``tushare`` or reads environment variables.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date, datetime, time, timedelta
from typing import Any

from finscope.models import SourceReference

from .models import DailyBar, Security


class TushareProviderError(RuntimeError):
    """Base error for a failed Tushare operation safe to show in the UI."""


class TushareCredentialError(TushareProviderError):
    """Raised when a provider needs credentials but none were configured."""


class TushareDataError(TushareProviderError):
    """Raised for network, permission, API, or invalid-response failures."""


def _normalise_api_date(value: str | date | datetime | None) -> str | None:
    """Convert a date-like value to Tushare's required ``YYYYMMDD`` format."""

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
    """Format Tushare lots with grouping and at most two decimals."""

    return f"{value:,.2f}".rstrip("0").rstrip(".")


class TushareProvider:
    """Read A-share securities and daily bars from the Tushare Pro API.

    ``start_date`` and ``end_date`` are explicitly passed to Tushare as
    ``YYYYMMDD``.  Supplying a ``watchlist`` limits both the securities returned
    and the symbols accepted by :meth:`get_daily_bars`.
    """

    def __init__(
        self,
        token: str | None = None,
        *,
        client: Any | None = None,
        watchlist: Iterable[str | Security] | None = None,
        start_date: str | date | datetime | None = None,
        end_date: str | date | datetime | None = None,
        lookback_days: int = 60,
    ) -> None:
        if client is None and not (token and token.strip()):
            raise TushareCredentialError(
                "Tushare token is required when no API client is supplied"
            )
        self._token = token.strip() if token else None
        self._client = client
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

        configured_end = _normalise_api_date(end_date)
        configured_start = _normalise_api_date(start_date)
        # A 60-calendar-day default gives the signal engine enough history for
        # its 20-day moving average while keeping real API requests bounded.
        if configured_start is None:
            end_for_window = (
                datetime.strptime(configured_end, "%Y%m%d").date()
                if configured_end
                else date.today()
            )
            configured_start = (end_for_window - timedelta(days=lookback_days)).strftime("%Y%m%d")
        self._start_date = configured_start
        self._end_date = configured_end
        if self._start_date and self._end_date and self._start_date > self._end_date:
            raise ValueError("start_date must not be after end_date")
        self._sources: dict[str, SourceReference] = {}

    @property
    def start_date(self) -> str | None:
        """Configured inclusive start date in the ``YYYYMMDD`` API format."""

        return self._start_date

    @property
    def end_date(self) -> str | None:
        """Configured inclusive end date in the ``YYYYMMDD`` API format."""

        return self._end_date

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            import tushare  # Imported only for a real, non-injected client.

            self._client = tushare.pro_api(self._token)
            return self._client
        except Exception as exc:  # pragma: no cover - depends on local SDK setup
            raise TushareDataError(
                "Unable to initialise the Tushare client. Check SDK installation "
                "and token permissions."
            ) from exc

    @staticmethod
    def _records(frame: Any, *, required_columns: set[str], endpoint: str) -> list[dict[str, Any]]:
        """Validate a pandas-like response without tying tests to pandas."""

        try:
            columns = set(frame.columns)
            records = frame.to_dict("records")
        except (AttributeError, TypeError, ValueError) as exc:
            raise TushareDataError(f"Tushare {endpoint} returned an invalid table") from exc
        missing = required_columns - columns
        if missing:
            joined = ", ".join(sorted(missing))
            raise TushareDataError(
                f"Tushare {endpoint} response is missing required columns: {joined}"
            )
        return records

    @staticmethod
    def _call(client: Any, endpoint: str, **kwargs: Any) -> Any:
        try:
            return getattr(client, endpoint)(**kwargs)
        except (AttributeError, TypeError) as exc:
            raise TushareDataError(f"Tushare client does not support {endpoint}") from exc
        except Exception as exc:
            # Do not expose SDK exception text: it may contain a request URL or token.
            raise TushareDataError(
                f"Tushare {endpoint} request failed. Check network, API permissions, "
                "and rate limits."
            ) from exc

    def list_securities(self) -> list[Security]:
        """Map ``stock_basic`` rows to validated FinScope securities."""

        # Watchlist entries saved locally already contain the display name.
        # Returning them directly avoids an unnecessary full-market
        # ``stock_basic`` request (which often has separate API permissions).
        if self._local_securities is not None:
            return [self._local_securities[code] for code in self._watchlist]

        frame = self._call(
            self._get_client(),
            "stock_basic",
            exchange="",
            list_status="L",
            fields="ts_code,name",
        )
        records = self._records(
            frame, required_columns={"ts_code", "name"}, endpoint="stock_basic"
        )
        try:
            securities = [
                Security(ts_code=str(row["ts_code"]), name=str(row["name"]))
                for row in records
            ]
        except (KeyError, TypeError, ValueError) as exc:
            raise TushareDataError("Tushare stock_basic contains invalid security data") from exc

        if self._watchlist:
            by_code = {security.ts_code: security for security in securities}
            missing = [code for code in self._watchlist if code not in by_code]
            if missing:
                raise TushareDataError(
                    "Configured watchlist symbols were not returned by Tushare: "
                    + ", ".join(missing)
                )
            return [by_code[code] for code in self._watchlist]
        return sorted(securities, key=lambda item: item.ts_code)

    def get_daily_bars(
        self, ts_code: str, *, limit: int | None = None
    ) -> list[DailyBar]:
        """Map ``daily`` rows to chronological bars with source references."""

        if limit is not None and limit < 1:
            raise ValueError("limit must be a positive integer")
        if self._watchlist and ts_code not in self._watchlist:
            raise KeyError(f"unknown security outside configured watchlist: {ts_code}")

        kwargs: dict[str, Any] = {
            "ts_code": ts_code,
            "fields": "ts_code,trade_date,open,high,low,close,vol",
        }
        if self._start_date:
            kwargs["start_date"] = self._start_date
        if self._end_date:
            kwargs["end_date"] = self._end_date
        frame = self._call(self._get_client(), "daily", **kwargs)
        records = self._records(
            frame,
            required_columns={"ts_code", "trade_date", "open", "high", "low", "close", "vol"},
            endpoint="daily",
        )

        bars: list[DailyBar] = []
        try:
            for row in records:
                volume_lots = float(row["vol"])
                traded_at = datetime.combine(
                    datetime.strptime(str(row["trade_date"]), "%Y%m%d").date(),
                    time.min,
                )
                source_id = f"tushare-daily-{row['ts_code']}-{row['trade_date']}"
                self._sources[source_id] = SourceReference(
                    source_id=source_id,
                    source_type="market",
                    title=f"Tushare 日线行情 {row['ts_code']} · {row['trade_date']}",
                    published_at=traded_at,
                    excerpt=(
                        f"开盘 {float(row['open']):g}，最高 {float(row['high']):g}，"
                        f"最低 {float(row['low']):g}，收盘 {float(row['close']):g}，"
                        f"成交量 {_format_volume_lots(volume_lots)} 手。"
                    ),
                )
                bars.append(
                    DailyBar(
                        ts_code=str(row["ts_code"]),
                        traded_at=traded_at,
                        open=float(row["open"]),
                        high=float(row["high"]),
                        low=float(row["low"]),
                        close=float(row["close"]),
                        volume=volume_lots,
                        source_id=source_id,
                    )
                )
        except (KeyError, TypeError, ValueError) as exc:
            raise TushareDataError("Tushare daily contains invalid market-bar data") from exc

        bars.sort(key=lambda item: item.traded_at)
        return list(bars[-limit:] if limit is not None else bars)

    def get_sources(
        self, source_ids: Sequence[str] | None = None
    ) -> list[SourceReference]:
        """Return source references produced while daily bars were mapped."""

        if source_ids is None:
            return list(self._sources.values())
        missing = [source_id for source_id in source_ids if source_id not in self._sources]
        if missing:
            raise KeyError(f"unknown source IDs: {', '.join(missing)}")
        return [self._sources[source_id] for source_id in source_ids]
