"""Fast Tencent batch full-market quote & valuation universe provider.

Fetches 100 A-share securities per ``qt.gtimg.cn`` request across bounded
worker threads (~2-4s for the entire ~5,500-stock A-share market, zero WAF).
Returns both rich spot quotes (for instant homepage display) and
Tushare-compatible ``ts_code/trade_date/pe_ttm/pb`` rows for auditable exact
industry percentile enrichment.
"""

from __future__ import annotations

from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from math import isfinite
import re
from typing import Any, Callable

from finscope.services.http_resilience import fetch_text_resilient


TENCENT_BATCH_ENDPOINT = "https://qt.gtimg.cn/q="
TENCENT_REFERER = "https://gu.qq.com/"
_TS_CODE_RE = re.compile(r"^(\d{6})\.(SH|SZ|BJ)$", re.IGNORECASE)
_LINE_RE = re.compile(r'v_((?:sh|sz|bj)\d{6})="([^"]*)"')


class TencentValuationUniverseError(RuntimeError):
    """Raised when Tencent batch quotes return no usable rows."""


@dataclass(frozen=True, slots=True)
class TencentBatchQuote:
    ts_code: str
    name: str
    trade_date: str
    latest_price: float | None = None
    prev_close: float | None = None
    change_percent: float | None = None
    volume: float | None = None
    amount: float | None = None
    turnover_rate: float | None = None
    pe_ttm: float | None = None
    pe_dynamic: float | None = None
    pe_static: float | None = None
    pb: float | None = None
    volume_ratio: float | None = None
    circulating_mv: float | None = None
    total_mv: float | None = None


def _safe_float(value: object) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


def _positive_float(value: object) -> float | None:
    parsed = _safe_float(value)
    return parsed if parsed is not None and parsed > 0 else None


def _to_tencent_symbol(ts_code: str) -> str | None:
    match = _TS_CODE_RE.match(str(ts_code or "").strip())
    if not match:
        return None
    code, suffix = match.group(1), match.group(2).lower()
    return f"{suffix}{code}"


def _from_tencent_symbol(symbol: str) -> str | None:
    raw = str(symbol or "").strip().lower()
    if len(raw) != 8 or raw[:2] not in {"sh", "sz", "bj"} or not raw[2:].isdigit():
        return None
    return f"{raw[2:]}.{raw[:2].upper()}"


def _extract_trade_date(raw_time: str, *, as_of: datetime) -> str:
    digits = re.sub(r"\D", "", str(raw_time or ""))
    if len(digits) >= 8:
        candidate = digits[:8]
        try:
            parsed = datetime.strptime(candidate, "%Y%m%d")
            if 1990 <= parsed.year <= as_of.year + 1 and parsed.date() <= as_of.date():
                return candidate
        except ValueError:
            pass
    return as_of.strftime("%Y%m%d")


def parse_tencent_batch_payload(text: str, *, as_of: datetime) -> list[TencentBatchQuote]:
    """Parse one semicolon-delimited ``qt.gtimg.cn`` response payload."""

    quotes: list[TencentBatchQuote] = []
    for match in _LINE_RE.finditer(text or ""):
        ts_code = _from_tencent_symbol(match.group(1))
        if ts_code is None:
            continue
        fields = match.group(2).split("~")
        if len(fields) < 50:
            continue
        name = str(fields[1]).strip()
        code6 = str(fields[2]).strip()
        if not name or code6 != ts_code[:6]:
            continue
        price = _positive_float(fields[3])
        prev_close = _positive_float(fields[4])
        # Tencent field semantics (verified against qt.gtimg.cn & TencentMarketFactsProvider):
        # 6=volume(hands), 30=YYYYMMDDHHMMSS, 32=pct(%), 37=amount(万元), 38=turnover(%),
        # 39=PE(dynamic/TTM), 44=circ_mv(亿), 45=total_mv(亿), 46=PB(MRQ), 49=vol_ratio, 53=PE(static)
        amount_wan = _safe_float(fields[37])
        raw_pe = _safe_float(fields[39])
        raw_static_pe = _safe_float(fields[53]) if len(fields) > 53 else None
        raw_pb = _safe_float(fields[46])
        quotes.append(
            TencentBatchQuote(
                ts_code=ts_code,
                name=name,
                trade_date=_extract_trade_date(fields[30], as_of=as_of),
                latest_price=price,
                prev_close=prev_close,
                change_percent=_safe_float(fields[32]),
                volume=_safe_float(fields[6]),
                amount=(amount_wan * 10_000.0) if amount_wan is not None else None,
                turnover_rate=_safe_float(fields[38]),
                pe_ttm=raw_pe if (raw_pe is not None and raw_pe > 0) else None,
                pe_dynamic=raw_pe,
                pe_static=raw_static_pe,
                pb=raw_pb if (raw_pb is not None and raw_pb > 0) else None,
                volume_ratio=_safe_float(fields[49]),
                circulating_mv=_safe_float(fields[44]),
                total_mv=_safe_float(fields[45]),
            )
        )
    return quotes


class TencentValuationUniverseProvider:
    """Batch-fetch A-share quotes and PE/PB multiples via ``qt.gtimg.cn``."""

    provider_name = "Tencent"
    valuation_method = "tencent_qt_exact_industry"
    valuation_endpoint = "qt_batch_industry_percentile"

    def __init__(
        self,
        *,
        ts_codes: Iterable[str] | None = None,
        batch_size: int = 100,
        max_workers: int = 8,
        timeout: float = 8.0,
        fetcher: Callable[[str], str] | None = None,
    ) -> None:
        self._default_codes = tuple(dict.fromkeys(str(c).strip().upper() for c in (ts_codes or ()) if c))
        self._batch_size = max(1, min(100, int(batch_size)))
        self._max_workers = max(1, min(12, int(max_workers)))
        self._timeout = float(timeout)
        self._fetcher = fetcher

    def _fetch_chunk(self, symbols: list[str], *, as_of: datetime) -> list[TencentBatchQuote]:
        url = TENCENT_BATCH_ENDPOINT + ",".join(symbols)
        if self._fetcher is not None:
            text = self._fetcher(url)
        else:
            text = fetch_text_resilient(
                url,
                referer=TENCENT_REFERER,
                encoding="gbk",
                timeout=self._timeout,
                retries=1,
            )
        return parse_tencent_batch_payload(text, as_of=as_of)

    def fetch_quotes(
        self,
        ts_codes: Iterable[str] | None = None,
        *,
        as_of: datetime | None = None,
    ) -> list[TencentBatchQuote]:
        """Fetch full batch quotes across ``ts_codes`` concurrently."""

        resolved_as_of = as_of or datetime.now()
        raw_codes = tuple(ts_codes) if ts_codes is not None else self._default_codes
        symbols: list[str] = []
        seen: set[str] = set()
        for code in raw_codes:
            sym = _to_tencent_symbol(code)
            if sym and sym not in seen:
                seen.add(sym)
                symbols.append(sym)
        if not symbols:
            return []

        chunks = [
            symbols[i : i + self._batch_size]
            for i in range(0, len(symbols), self._batch_size)
        ]
        results: list[TencentBatchQuote] = []
        if len(chunks) == 1 or self._max_workers == 1:
            for chunk in chunks:
                try:
                    results.extend(self._fetch_chunk(chunk, as_of=resolved_as_of))
                except Exception:
                    continue
            return results

        with ThreadPoolExecutor(
            max_workers=min(self._max_workers, len(chunks)),
            thread_name_prefix="finscope-tencent-qt",
        ) as pool:
            futures = [pool.submit(self._fetch_chunk, chunk, as_of=resolved_as_of) for chunk in chunks]
            for future in as_completed(futures):
                try:
                    results.extend(future.result())
                except Exception:
                    continue
        return results

    def fetch_rows(
        self,
        *,
        as_of: datetime,
        ts_codes: Iterable[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Return Tushare-compatible ``ts_code/trade_date/pe_ttm/pb`` rows."""

        quotes = self.fetch_quotes(ts_codes=ts_codes, as_of=as_of)
        if not quotes:
            raise TencentValuationUniverseError("Tencent batch valuation universe returned no rows")
        return [
            {
                "ts_code": quote.ts_code,
                "trade_date": quote.trade_date,
                "pe_ttm": quote.pe_ttm,
                "pb": quote.pb,
            }
            for quote in quotes
        ]
