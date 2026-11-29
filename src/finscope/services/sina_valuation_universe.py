"""Sina full-market valuation fallback for explicit peer research refreshes."""

from __future__ import annotations

import json
from datetime import datetime
from math import isfinite
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import urlopen


SINA_UNIVERSE_ENDPOINT = (
    "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "Market_Center.getHQNodeData"
)


class SinaValuationUniverseError(RuntimeError):
    """Safe error for a missing or malformed Sina market snapshot."""


def _ts_code(symbol: object) -> str | None:
    value = str(symbol or "").strip().lower()
    if len(value) != 8 or value[:2] not in {"sh", "sz", "bj"} or not value[2:].isdigit():
        return None
    return f"{value[2:]}.{value[:2].upper()}"


def _positive(value: object) -> float | None:
    if value in (None, "", "-"):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) and parsed > 0 else None


class SinaValuationUniverseProvider:
    """Page Sina's current all-A-share snapshot into common valuation rows.

    Sina publishes a simultaneous quote snapshot but no per-row trade date.
    The caller supplies the persisted latest daily-bar date as the bounded
    comparison date; the evidence source records this provider and method so
    it is never mistaken for historical Tushare data.
    """

    provider_name = "Sina"
    valuation_method = "sina_hq_node_exact_industry"
    valuation_endpoint = "Market_Center.getHQNodeData"

    def __init__(
        self, *, opener: Callable[..., Any] = urlopen, page_size: int = 100, timeout: int = 10,
    ) -> None:
        if page_size < 1 or page_size > 100:
            raise ValueError("page_size must be between 1 and 100")
        self._opener = opener
        self._page_size = page_size
        self._timeout = timeout

    def fetch_rows(self, *, as_of: datetime) -> list[dict[str, object]]:
        rows: list[dict[str, object]] = []
        page = 1
        while True:
            payload = self._request_page(page)
            if not payload:
                break
            for item in payload:
                if not isinstance(item, dict):
                    continue
                ts_code = _ts_code(item.get("symbol"))
                if ts_code is None:
                    continue
                rows.append({
                    "ts_code": ts_code,
                    "trade_date": as_of.strftime("%Y%m%d"),
                    "pe_ttm": _positive(item.get("per")),
                    "pb": _positive(item.get("pb")),
                })
            if len(payload) < self._page_size:
                break
            page += 1
        if not rows:
            raise SinaValuationUniverseError("Sina valuation universe unavailable")
        return rows

    def _request_page(self, page: int) -> list[dict[str, object]]:
        query = urlencode({
            "page": page, "num": self._page_size, "sort": "symbol", "asc": 1,
            "node": "hs_a", "symbol": "", "_s_r_a": "init",
        })
        try:
            with self._opener(f"{SINA_UNIVERSE_ENDPOINT}?{query}", timeout=self._timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception as error:
            raise SinaValuationUniverseError("Sina valuation universe unavailable") from error
        if not isinstance(payload, list):
            raise SinaValuationUniverseError("Sina valuation universe unavailable")
        return payload
