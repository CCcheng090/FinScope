"""Direct Eastmoney ``datacenter-web`` / ``datacenter`` financial & forecast providers.

Unlike ``push2*.eastmoney.com`` (frequently TLS-reset by Eastmoney WAF), the
``datacenter-web`` and ``datacenter`` F10 APIs serve complete A-share report
cross-sections (5,500+ companies in ~12 concurrent pages) and sub-second
single-stock F10 summaries without API keys or Tushare point limits.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from math import isfinite
from typing import Any
from urllib.parse import quote, urlencode

from finscope.models import SourceReference
from finscope.research import FactAvailability, FinancialSnapshot, VerifiedEvent
from finscope.services.event_impact_rules import classify_event_impacts
from finscope.services.financial_refresh import FinancialFetch
from finscope.services.http_resilience import fetch_json_resilient


DATACENTER_WEB_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
DATACENTER_F10_URL = "https://datacenter.eastmoney.com/securities/api/data/v1/get"
DATACENTER_REFERER = "https://data.eastmoney.com/"
F10_REFERER = "https://emweb.securities.eastmoney.com/"


@dataclass(frozen=True, slots=True)
class MarketFinancialBatchResult:
    period: str
    report_period_end: datetime
    source: SourceReference
    snapshots: dict[str, FinancialSnapshot]


@dataclass(frozen=True, slots=True)
class MarketForecastBatchResult:
    events_by_code: dict[str, list[VerifiedEvent]]
    sources: tuple[SourceReference, ...]
    batch_source_id: str


def _safe_float(value: object) -> float | None:
    if value in (None, "", "-", "--", "nan", "NaN"):
        return None
    try:
        parsed = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


def _parse_date(value: object) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    token = raw[:10]
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(token if fmt == "%Y-%m-%d" else raw[:8], fmt)
        except ValueError:
            continue
    return None


def _normalize_code(raw: object, known_codes: set[str] | None = None) -> str | None:
    text = str(raw or "").strip().upper()
    if not text:
        return None
    if "." in text:
        head, tail = text.split(".", 1)
        if len(head) == 6 and head.isdigit() and tail in {"SH", "SZ", "BJ"}:
            return f"{head}.{tail}"
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) != 6:
        return None
    if known_codes:
        for suffix in ("SH", "SZ", "BJ"):
            candidate = f"{digits}.{suffix}"
            if candidate in known_codes:
                return candidate
    if digits.startswith("6"):
        return f"{digits}.SH"
    if digits.startswith(("4", "8", "9")):
        return f"{digits}.BJ"
    return f"{digits}.SZ"


def _candidate_report_dates(as_of: datetime) -> list[str]:
    """Return recent quarter-end dates (YYYY-MM-DD) newest first."""

    year = as_of.year
    quarters = (
        f"{year}-12-31",
        f"{year}-09-30",
        f"{year}-06-30",
        f"{year}-03-31",
        f"{year - 1}-12-31",
        f"{year - 1}-09-30",
        f"{year - 1}-06-30",
    )
    today_str = as_of.strftime("%Y-%m-%d")
    return [q for q in quarters if q <= today_str][:4]


def _default_json_get(url: str, *, referer: str, timeout: float = 12.0) -> dict[str, Any]:
    payload = fetch_json_resilient(
        url,
        referer=referer,
        timeout=timeout,
        retries=1,
    )
    return payload if isinstance(payload, dict) else {}


def _fetch_paginated_report(
    *,
    report_name: str,
    columns: str,
    filter_expr: str,
    page_size: int = 500,
    max_pages: int = 20,
    max_workers: int = 4,
    sort_columns: str | None = None,
    sort_types: str | None = None,
    json_get: Callable[..., dict[str, Any]] = _default_json_get,
) -> list[dict[str, Any]]:
    def _page_url(page_number: int) -> str:
        params: dict[str, object] = {
            "reportName": report_name,
            "columns": columns,
            "filter": filter_expr,
            "pageNumber": page_number,
            "pageSize": page_size,
            "source": "WEB",
            "client": "WEB",
        }
        if sort_columns:
            params["sortColumns"] = sort_columns
        if sort_types:
            params["sortTypes"] = sort_types
        return f"{DATACENTER_WEB_URL}?{urlencode(params)}"

    first = json_get(_page_url(1), referer=DATACENTER_REFERER)
    result = first.get("result") if isinstance(first, dict) else None
    if not isinstance(result, dict):
        return []
    first_rows = result.get("data")
    if not isinstance(first_rows, list) or not first_rows:
        return []
    total_pages = min(int(result.get("pages") or 1), max_pages)
    rows: list[dict[str, Any]] = [row for row in first_rows if isinstance(row, dict)]
    if total_pages <= 1:
        return rows

    with ThreadPoolExecutor(
        max_workers=min(max_workers, total_pages - 1),
        thread_name_prefix="finscope-em-dc",
    ) as pool:
        futures = [
            pool.submit(json_get, _page_url(page_no), referer=DATACENTER_REFERER)
            for page_no in range(2, total_pages + 1)
        ]
        for future in as_completed(futures):
            try:
                payload = future.result()
            except Exception:
                continue
            page_result = payload.get("result") if isinstance(payload, dict) else None
            page_rows = page_result.get("data") if isinstance(page_result, dict) else None
            if isinstance(page_rows, list):
                rows.extend(row for row in page_rows if isinstance(row, dict))
    return rows


def fetch_market_financials_batch(
    *,
    as_of: datetime,
    checked_at: datetime,
    known_codes: Sequence[str] | set[str] | None = None,
    min_companies: int = 500,
    json_get: Callable[..., dict[str, Any]] = _default_json_get,
) -> MarketFinancialBatchResult | None:
    """Fetch full-market latest quarterly financials from ``datacenter-web``."""

    known_set = {str(code).upper() for code in known_codes} if known_codes else None
    chosen_period: str | None = None
    first_cpd_rows: list[dict[str, Any]] = []
    cpd_total_pages = 1

    # Probe only page 1 first to identify the newest published report period cleanly.
    for period_iso in _candidate_report_dates(as_of):
        probe_url = (
            f"{DATACENTER_WEB_URL}?"
            + urlencode({
                "reportName": "RPT_LICO_FN_CPD",
                "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,NOTICE_DATE,YSTZ,SJLTZ,WEIGHTAVG_ROE,MGJYXJJE,XSMLL",
                "filter": f"(REPORTDATE='{period_iso}')",
                "pageNumber": 1,
                "pageSize": 500,
                "source": "WEB",
                "client": "WEB",
            })
        )
        try:
            first = json_get(probe_url, referer=DATACENTER_REFERER)
        except Exception:
            first = {}
        res = first.get("result") if isinstance(first, dict) else None
        data = res.get("data") if isinstance(res, dict) else None
        count = int(res.get("count") or len(data or ())) if isinstance(res, dict) else 0
        if isinstance(data, list) and data and (
            count >= min_companies or (known_set and len(known_set) < min_companies)
        ):
            chosen_period = period_iso
            first_cpd_rows = [row for row in data if isinstance(row, dict)]
            cpd_total_pages = min(int(res.get("pages") or 1), 16)
            break

    if not first_cpd_rows or chosen_period is None:
        return None

    # Fetch remaining CPD pages AND full Balance Sheet pages concurrently!
    cpd_rows: list[dict[str, Any]] = list(first_cpd_rows)
    debt_by_code: dict[str, float] = {}

    def _cpd_url(page_no: int) -> str:
        return f"{DATACENTER_WEB_URL}?" + urlencode({
            "reportName": "RPT_LICO_FN_CPD",
            "columns": "SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,NOTICE_DATE,YSTZ,SJLTZ,WEIGHTAVG_ROE,MGJYXJJE,XSMLL",
            "filter": f"(REPORTDATE='{chosen_period}')",
            "pageNumber": page_no,
            "pageSize": 500,
            "source": "WEB",
            "client": "WEB",
        })

    def _fetch_balance() -> dict[str, float]:
        out: dict[str, float] = {}
        try:
            bal_rows = _fetch_paginated_report(
                report_name="RPT_DMSK_FN_BALANCE",
                columns="SECURITY_CODE,REPORT_DATE,DEBT_ASSET_RATIO",
                filter_expr=f"(REPORT_DATE='{chosen_period}')",
                page_size=500,
                max_pages=16,
                max_workers=6,
                json_get=json_get,
            )
            for row in bal_rows:
                code = _normalize_code(row.get("SECURITY_CODE"), known_set)
                debt = _safe_float(row.get("DEBT_ASSET_RATIO"))
                if code and debt is not None:
                    out[code] = debt
        except Exception:
            pass
        return out

    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="finscope-em-fin") as pool:
        bal_future = pool.submit(_fetch_balance)
        cpd_futures = [
            pool.submit(json_get, _cpd_url(page_no), referer=DATACENTER_REFERER)
            for page_no in range(2, cpd_total_pages + 1)
        ]
        for future in as_completed(cpd_futures):
            try:
                payload = future.result()
            except Exception:
                continue
            page_res = payload.get("result") if isinstance(payload, dict) else None
            page_rows = page_res.get("data") if isinstance(page_res, dict) else None
            if isinstance(page_rows, list):
                cpd_rows.extend(row for row in page_rows if isinstance(row, dict))
        try:
            debt_by_code = bal_future.result()
        except Exception:
            debt_by_code = {}

    period_compact = chosen_period.replace("-", "")
    report_end = datetime.strptime(chosen_period, "%Y-%m-%d")
    source_id = f"eastmoney-datacenter-cpd-{period_compact}-{checked_at:%Y%m%d}"
    source = SourceReference(
        source_id=source_id,
        source_type="financial",
        title=f"东方财富数据中心全市场财务报表 ({chosen_period})",
        published_at=checked_at,
        excerpt=(
            f"datacenter-web 并发横截面同步：RPT_LICO_FN_CPD + RPT_DMSK_FN_BALANCE，"
            f"报告期 {chosen_period}，覆盖 {len(cpd_rows)} 家公司（含资产负债率 {len(debt_by_code)} 家）。"
        ),
    )

    snapshots: dict[str, FinancialSnapshot] = {}
    for row in cpd_rows:
        code = _normalize_code(row.get("SECURITY_CODE"), known_set)
        if not code:
            continue
        if known_set and code not in known_set:
            continue
        rev_yoy = _safe_float(row.get("YSTZ"))
        np_yoy = _safe_float(row.get("SJLTZ"))
        roe = _safe_float(row.get("WEIGHTAVG_ROE"))
        ocf = _safe_float(row.get("MGJYXJJE"))
        debt = debt_by_code.get(code)
        gross_margin = _safe_float(row.get("XSMLL"))
        pub_dt = _parse_date(row.get("NOTICE_DATE")) or report_end
        if all(v is None for v in (rev_yoy, np_yoy, roe, ocf, debt)):
            continue
        snapshots[code] = FinancialSnapshot(
            report_period_end=report_end,
            published_at=pub_dt,
            source_id=source_id,
            revenue_yoy=rev_yoy,
            net_profit_yoy=np_yoy,
            roe=roe,
            operating_cashflow=ocf,
            operating_cashflow_unit="per_share_cny" if ocf is not None else "unknown",
            debt_to_asset=debt,
            gross_profit_margin=gross_margin,
            source_verified=True,
        )

    if not snapshots:
        return None
    return MarketFinancialBatchResult(
        period=period_compact,
        report_period_end=report_end,
        source=source,
        snapshots=snapshots,
    )


def fetch_performance_forecasts_batch(
    *,
    now: datetime,
    lookback_days: int = 35,
    known_codes: Sequence[str] | set[str] | None = None,
    json_get: Callable[..., dict[str, Any]] = _default_json_get,
) -> MarketForecastBatchResult | None:
    """Fetch recent A-share performance forecasts from ``RPT_PUBLIC_OP_PREDICT``."""

    since_str = (now - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
    known_set = {str(code).upper() for code in known_codes} if known_codes else None
    try:
        rows = _fetch_paginated_report(
            report_name="RPT_PUBLIC_OP_PREDICT",
            columns="SECURITY_CODE,SECURITY_NAME_ABBR,REPORTDATE,NOTICE_DATE,FORECASTTYPE,FORECASTCONTENT,CHANGEREASONDSCRPT",
            filter_expr=f"(NOTICE_DATE>='{since_str}')",
            page_size=500,
            max_pages=6,
            max_workers=2,
            sort_columns="NOTICE_DATE",
            sort_types="-1",
            json_get=json_get,
        )
    except Exception:
        return None
    if not rows:
        return None

    batch_source_id = f"eastmoney-datacenter-predict-{now:%Y%m%d}"
    sources: list[SourceReference] = [
        SourceReference(
            source_id=batch_source_id,
            source_type="announcement",
            title=f"东方财富数据中心业绩预告 ({since_str} 至今)",
            published_at=now,
            excerpt=f"RPT_PUBLIC_OP_PREDICT 拉取近 {lookback_days} 日业绩预告共 {len(rows)} 条。",
        )
    ]
    events: list[VerifiedEvent] = []
    seen_event_ids: set[str] = set()
    for row in rows:
        code = _normalize_code(row.get("SECURITY_CODE"), known_set)
        if not code:
            continue
        occurred = _parse_date(row.get("NOTICE_DATE"))
        if occurred is None or occurred > now + timedelta(days=1):
            continue
        forecast_type = str(row.get("FORECASTTYPE") or "").strip()
        content = str(row.get("FORECASTCONTENT") or "").strip()
        reason = str(row.get("CHANGEREASONDSCRPT") or "").strip()
        summary = content or forecast_type
        if not summary:
            continue
        title = f"业绩预告：{summary[:180]}"
        suffix = sha256(f"{code}|{occurred.isoformat()}|{title}".encode("utf-8")).hexdigest()[:12]
        event_id = f"performance_forecast-{code}-{suffix}"
        if event_id in seen_event_ids:
            continue
        seen_event_ids.add(event_id)
        event_src_id = f"em-predict-{code}-{suffix}"
        excerpt_body = content or reason or title
        sources.append(
            SourceReference(
                source_id=event_src_id,
                source_type="announcement",
                title=f"东方财富业绩预告 · {title}",
                published_at=occurred,
                excerpt=excerpt_body[:500],
            )
        )
        events.append(
            VerifiedEvent(
                event_id=event_id,
                ts_code=code,
                kind="performance_forecast",
                title=title,
                occurred_at=occurred,
                source_id=event_src_id,
                verified=True,
                severity=None,
            )
        )

    classified = list(classify_event_impacts(events))
    by_code: dict[str, list[VerifiedEvent]] = {}
    for ev in classified:
        by_code.setdefault(ev.ts_code, []).append(ev)

    return MarketForecastBatchResult(
        events_by_code=by_code,
        sources=tuple(sources),
        batch_source_id=batch_source_id,
    )


class EastmoneyDatacenterFinancialProvider:
    """Single-stock sub-second F10 financial provider (``RPT_F10_FINANCE_MAINFINADATA``)."""

    provider = "EastmoneyDatacenter"
    endpoint = "RPT_F10_FINANCE_MAINFINADATA"

    def __init__(
        self,
        *,
        json_get: Callable[..., dict[str, Any]] = _default_json_get,
    ) -> None:
        self._json_get = json_get

    def fetch_financial(self, ts_code: str, *, checked_at: datetime) -> FinancialFetch:
        secu = str(ts_code or "").strip().upper()
        if "." not in secu:
            return FinancialFetch(
                self.provider, self.endpoint, FactAvailability.INVALID, checked_at,
                error_code="invalid_code",
            )
        filter_expr = quote(f'(SECUCODE="{secu}")')
        url = (
            f"{DATACENTER_F10_URL}?reportName={self.endpoint}"
            "&columns=SECUCODE,REPORT_DATE,NOTICE_DATE,TOTALOPERATEREVETZ,"
            "PARENTNETPROFITTZ,ROEJQ,ZCFZL,MGJYXJJE,XSMLL,XSJLL"
            f"&filter={filter_expr}&pageNumber=1&pageSize=4"
            "&sortTypes=-1&sortColumns=REPORT_DATE&source=HSF10&client=PC"
        )
        try:
            payload = self._json_get(url, referer=F10_REFERER, timeout=8.0)
        except Exception:
            return FinancialFetch(
                self.provider, self.endpoint, FactAvailability.UNAVAILABLE, checked_at,
                error_code="request_failed",
            )
        result = payload.get("result") if isinstance(payload, dict) else None
        rows = result.get("data") if isinstance(result, dict) else None
        if not isinstance(rows, list) or not rows:
            return FinancialFetch(
                self.provider, self.endpoint, FactAvailability.EMPTY, checked_at,
                error_code="empty_response",
            )

        chosen_row: dict[str, Any] | None = None
        chosen_date: datetime | None = None
        for row in rows:
            if not isinstance(row, dict):
                continue
            rdate = _parse_date(row.get("REPORT_DATE"))
            if rdate is None or rdate > checked_at + timedelta(days=1):
                continue
            chosen_row = row
            chosen_date = rdate
            break
        if chosen_row is None or chosen_date is None:
            return FinancialFetch(
                self.provider, self.endpoint, FactAvailability.EMPTY, checked_at,
                error_code="empty_response",
            )

        rev_yoy = _safe_float(chosen_row.get("TOTALOPERATEREVETZ"))
        np_yoy = _safe_float(chosen_row.get("PARENTNETPROFITTZ"))
        roe = _safe_float(chosen_row.get("ROEJQ"))
        debt = _safe_float(chosen_row.get("ZCFZL"))
        ocf = _safe_float(chosen_row.get("MGJYXJJE"))
        gross_margin = _safe_float(chosen_row.get("XSMLL"))
        net_margin = _safe_float(chosen_row.get("XSJLL"))
        pub_dt = _parse_date(chosen_row.get("NOTICE_DATE")) or chosen_date
        if all(v is None for v in (rev_yoy, np_yoy, roe, debt, ocf)):
            return FinancialFetch(
                self.provider, self.endpoint, FactAvailability.INVALID, checked_at,
                error_code="missing_required_fields",
            )

        source_id = f"em-f10-fin-{secu}-{chosen_date:%Y%m%d}"
        source = SourceReference(
            source_id=source_id,
            source_type="financial",
            title=f"东方财富 F10 财务主指标 {secu} ({chosen_date:%Y-%m-%d})",
            published_at=pub_dt,
            excerpt=(
                f"报告期={chosen_date:%Y-%m-%d}；营收同比={rev_yoy}；净利同比={np_yoy}；"
                f"ROE={roe}；资产负债率={debt}；每股经营现金流={ocf}。"
            ),
        )
        snapshot = FinancialSnapshot(
            report_period_end=chosen_date,
            published_at=pub_dt,
            source_id=source_id,
            revenue_yoy=rev_yoy,
            net_profit_yoy=np_yoy,
            roe=roe,
            operating_cashflow=ocf,
            operating_cashflow_unit="per_share_cny" if ocf is not None else "unknown",
            debt_to_asset=debt,
            gross_profit_margin=gross_margin,
            net_profit_margin=net_margin,
            source_verified=True,
        )
        return FinancialFetch(
            self.provider,
            self.endpoint,
            FactAvailability.AVAILABLE,
            checked_at,
            snapshot=snapshot,
            source=source,
        )
