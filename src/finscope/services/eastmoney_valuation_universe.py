"""Public Eastmoney full-market valuation fallback.

The provider deliberately returns the same row keys used by Tushare
``daily_basic`` so percentile enrichment can consume a source-verified
universe without special casing the transport.  It only fetches data when an
explicit refresh asks for it; callers remain responsible for persistence and
for recording the source/audit evidence.
"""

from __future__ import annotations

from datetime import datetime
from math import isfinite
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import urlopen
from zoneinfo import ZoneInfo


EASTMONEY_UNIVERSE_ENDPOINT = "https://push2.eastmoney.com/api/qt/clist/get"
_SHANGHAI = ZoneInfo("Asia/Shanghai")


class EastmoneyValuationUniverseError(RuntimeError):
    """A safe, provider-neutral universe retrieval failure."""


def _positive_number(value: object) -> float | None:
    if value in (None, "", "-"):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) and parsed > 0 else None


def _ts_code(code: object, market: object) -> str | None:
    raw_code = str(code or "").strip()
    if not raw_code.isdigit() or len(raw_code) > 6:
        return None
    code_text = raw_code.zfill(6)
    try:
        market_id = int(market)
    except (TypeError, ValueError):
        return None

    # Eastmoney currently uses 1 for Shanghai and 0 for Shenzhen.  BSE
    # securities are published through the Shenzhen bucket by this endpoint,
    # so their code family determines the .BJ suffix instead.
    if code_text.startswith(("4", "8")) and market_id == 0:
        suffix = "BJ"
    elif market_id == 1:
        suffix = "SH"
    elif market_id == 0:
        suffix = "SZ"
    else:
        return None
    return f"{code_text}.{suffix}"


def _trade_date(timestamp: object, fallback: datetime) -> str:
    """Return the Eastmoney quote date in China Standard Time.

    ``f124`` is a Unix timestamp.  A malformed/missing timestamp is not an
    excuse to label a row with an arbitrary current date, so the explicit
    refresh cutoff is used as a bounded fallback.
    """

    try:
        parsed = float(timestamp)
        if not isfinite(parsed) or parsed <= 0:
            raise ValueError
        # Some transports encode epoch milliseconds.  Normalize both forms.
        if parsed >= 10_000_000_000:
            parsed /= 1000
        observed = datetime.fromtimestamp(parsed, tz=_SHANGHAI)
        if observed.year < 1990 or observed.year > fallback.year + 1:
            raise ValueError
        return observed.strftime("%Y%m%d")
    except (OSError, OverflowError, TypeError, ValueError):
        return fallback.astimezone(_SHANGHAI).strftime("%Y%m%d") if fallback.tzinfo else fallback.strftime("%Y%m%d")


class EastmoneyValuationUniverseProvider:
    """Page the public Eastmoney list endpoint into Tushare-compatible rows."""

    provider_name = "Eastmoney"
    valuation_method = "eastmoney_clist_exact_industry"
    valuation_endpoint = "clist_industry_percentile"

    def __init__(
        self,
        *,
        opener: Callable[..., Any] = urlopen,
        page_size: int = 500,
        timeout: int = 10,
    ) -> None:
        if page_size <= 0:
            raise ValueError("page_size must be positive")
        self._opener = opener
        self._page_size = page_size
        self._timeout = timeout

    def fetch_rows(self, *, as_of: datetime) -> list[dict[str, object]]:
        """Fetch all pages as ``ts_code/trade_date/pe_ttm/pb`` dictionaries.

        Invalid or loss-making multiples remain as ``None`` so the common
        enrichment layer can apply its existing positive-only peer rule.  An
        invalid code or unknown market is skipped rather than guessed.
        """

        rows: list[dict[str, object]] = []
        expected_total: int | None = None
        page = 1
        while expected_total is None or (page - 1) * self._page_size < expected_total:
            payload = self._request_page(page)
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, dict):
                raise EastmoneyValuationUniverseError("Eastmoney valuation universe unavailable")
            page_rows = data.get("diff")
            if not isinstance(page_rows, list):
                raise EastmoneyValuationUniverseError("Eastmoney valuation universe unavailable")
            try:
                expected_total = int(data.get("total"))
            except (TypeError, ValueError):
                expected_total = len(page_rows)

            for item in page_rows:
                if not isinstance(item, dict):
                    continue
                ts_code = _ts_code(item.get("f12"), item.get("f13"))
                if ts_code is None:
                    continue
                rows.append(
                    {
                        "ts_code": ts_code,
                        "trade_date": _trade_date(item.get("f124"), as_of),
                        "pe_ttm": _positive_number(item.get("f9")),
                        "pb": _positive_number(item.get("f23")),
                    }
                )

            if not page_rows:
                break
            page += 1
        return rows

    def _request_page(self, page: int) -> dict[str, object]:
        query = urlencode(
            {
                "pn": page,
                "pz": self._page_size,
                "po": 1,
                "np": 1,
                "fltt": 2,
                "invt": 2,
                "fid": "f3",
                "fs": "m:0+t:6,m:0+t:13,m:0+t:80,m:1+t:2,m:1+t:23",
                "fields": "f12,f13,f9,f23,f124",
            }
        )
        try:
            with self._opener(f"{EASTMONEY_UNIVERSE_ENDPOINT}?{query}", timeout=self._timeout) as response:
                import json

                payload = json.loads(response.read().decode("utf-8"))
        except Exception as error:
            raise EastmoneyValuationUniverseError("Eastmoney valuation universe unavailable") from error
        if not isinstance(payload, dict):
            raise EastmoneyValuationUniverseError("Eastmoney valuation universe unavailable")
        return payload
