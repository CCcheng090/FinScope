"""Sina full-market valuation fallback for explicit peer research refreshes."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from math import isfinite
from threading import Lock
import time
from typing import Any, Callable
from urllib.parse import urlencode
from urllib.request import urlopen


SINA_UNIVERSE_ENDPOINT = (
    "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
    "Market_Center.getHQNodeData"
)
_CACHE_LOCK = Lock()
_CACHE_TTL = timedelta(minutes=30)
_CACHED_RAW_ITEMS: tuple[datetime, list[dict[str, Any]]] | None = None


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
        self,
        *,
        opener: Callable[..., Any] = urlopen,
        page_size: int = 100,
        timeout: int = 8,
        total_timeout: float = 45.0,
    ) -> None:
        if page_size < 1 or page_size > 100:
            raise ValueError("page_size must be between 1 and 100")
        self._opener = opener
        self._page_size = page_size
        self._timeout = timeout
        self._total_timeout = total_timeout

    def fetch_rows(self, *, as_of: datetime) -> list[dict[str, object]]:
        global _CACHED_RAW_ITEMS
        use_live_optimizations = self._opener is urlopen
        if use_live_optimizations:
            with _CACHE_LOCK:
                if _CACHED_RAW_ITEMS is not None:
                    cached_at, cached_items = _CACHED_RAW_ITEMS
                    if datetime.now() - cached_at <= _CACHE_TTL:
                        return self._format_rows(cached_items, as_of=as_of)

        raw_items: list[dict[str, Any]] = []
        deadline = time.monotonic() + self._total_timeout
        if use_live_optimizations:
            page = 1
            while page <= 70:
                if time.monotonic() >= deadline:
                    raise SinaValuationUniverseError("Sina valuation universe timed out")
                batch_pages = list(range(page, min(page + 6, 71)))
                with ThreadPoolExecutor(max_workers=6, thread_name_prefix="finscope-sina-val") as pool:
                    results = list(pool.map(self._request_page, batch_pages))
                done = False
                for payload in results:
                    if not payload:
                        done = True
                        break
                    raw_items.extend(item for item in payload if isinstance(item, dict))
                    if len(payload) < self._page_size:
                        done = True
                        break
                if done:
                    break
                page += len(batch_pages)
        else:
            page = 1
            while True:
                payload = self._request_page(page)
                if not payload:
                    break
                raw_items.extend(item for item in payload if isinstance(item, dict))
                if len(payload) < self._page_size:
                    break
                page += 1

        rows = self._format_rows(raw_items, as_of=as_of)
        if not rows:
            raise SinaValuationUniverseError("Sina valuation universe unavailable")
        if use_live_optimizations:
            with _CACHE_LOCK:
                _CACHED_RAW_ITEMS = (datetime.now(), raw_items)
        return rows

    @staticmethod
    def _format_rows(raw_items: list[dict[str, Any]], *, as_of: datetime) -> list[dict[str, object]]:
        trade_date = as_of.strftime("%Y%m%d")
        rows: list[dict[str, object]] = []
        for item in raw_items:
            ts_code = _ts_code(item.get("symbol"))
            if ts_code is None:
                continue
            rows.append({
                "ts_code": ts_code,
                "trade_date": trade_date,
                "pe_ttm": _positive(item.get("per")),
                "pb": _positive(item.get("pb")),
            })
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
