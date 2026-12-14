"""Free Baostock quarterly financial fallback provider with full source provenance."""

from __future__ import annotations

from datetime import datetime
from math import isfinite
from threading import Lock
from typing import Any

from finscope.models import SourceReference
from finscope.research import FactAvailability, FinancialSnapshot
from finscope.services.financial_refresh import FinancialFetch


_BAOSTOCK_LOCK = Lock()


def _to_bs_code(ts_code: str) -> str | None:
    parts = ts_code.strip().upper().split(".", 1)
    if len(parts) != 2 or not parts[0].isdigit() or len(parts[0]) != 6:
        return None
    if parts[1] not in {"SH", "SZ"}:
        return None
    return f"{parts[1].lower()}.{parts[0]}"


def _num(value: object) -> float | None:
    if value in (None, "", "-", "--"):
        return None
    try:
        parsed = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


def _pct(value: object) -> float | None:
    parsed = _num(value)
    return round(parsed * 100.0, 4) if parsed is not None else None


def _parse_date(value: object) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text[:10])
    except ValueError:
        return None


def _first_row(result: Any) -> dict[str, str] | None:
    if result is None or str(getattr(result, "error_code", "1")) != "0":
        return None
    fields = list(getattr(result, "fields", ()))
    if not fields:
        return None
    while result.next():
        values = result.get_row_data()
        if len(values) == len(fields):
            return dict(zip(fields, values))
    return None


def _candidate_quarters(as_of: datetime) -> tuple[tuple[int, int], ...]:
    """Return latest 4 reporting quarters in descending order."""

    y, m = as_of.year, as_of.month
    if m >= 10:
        start = (y, 3)
    elif m >= 8:
        start = (y, 2)
    elif m >= 4:
        start = (y, 1)
    else:
        start = (y - 1, 4)
    quarters: list[tuple[int, int]] = []
    cy, cq = start
    for _ in range(4):
        quarters.append((cy, cq))
        cq -= 1
        if cq == 0:
            cq = 4
            cy -= 1
    return tuple(quarters)


class BaostockFinancialProvider:
    """Fetch source-backed quarterly financial facts from Baostock as free fallback."""

    endpoint = "query_profit+growth+balance+cash_flow"

    def __init__(self, *, client: Any | None = None) -> None:
        self._client = client

    def _client_or_import(self) -> Any:
        if self._client is not None:
            return self._client
        import baostock

        return baostock

    def fetch_financial(self, ts_code: str, *, checked_at: datetime) -> FinancialFetch:
        bs_code = _to_bs_code(ts_code)
        if bs_code is None:
            return FinancialFetch(
                provider="Baostock",
                endpoint=self.endpoint,
                availability=FactAvailability.NOT_COVERED,
                checked_at=checked_at,
                error_code="unsupported_exchange",
            )
        try:
            client = self._client_or_import()
        except Exception:
            return FinancialFetch(
                provider="Baostock",
                endpoint=self.endpoint,
                availability=FactAvailability.UNAVAILABLE,
                checked_at=checked_at,
                error_code="client_unavailable",
            )

        profit = growth = balance = cashflow = prev_profit = None
        chosen_quarter: tuple[int, int] | None = None
        with _BAOSTOCK_LOCK:
            logged_in = False
            try:
                lg = client.login()
                if str(getattr(lg, "error_code", "1")) != "0":
                    return FinancialFetch(
                        provider="Baostock",
                        endpoint=self.endpoint,
                        availability=FactAvailability.UNAVAILABLE,
                        checked_at=checked_at,
                        error_code="login_failed",
                    )
                logged_in = True
                for year, quarter in _candidate_quarters(checked_at):
                    candidate_profit = _first_row(client.query_profit_data(code=bs_code, year=year, quarter=quarter))
                    candidate_balance = _first_row(client.query_balance_data(code=bs_code, year=year, quarter=quarter))
                    if candidate_profit is not None or candidate_balance is not None:
                        profit = candidate_profit
                        balance = candidate_balance
                        growth = _first_row(client.query_growth_data(code=bs_code, year=year, quarter=quarter))
                        cashflow = _first_row(client.query_cash_flow_data(code=bs_code, year=year, quarter=quarter))
                        if profit and _num(profit.get("MBRevenue")) is not None:
                            prev_profit = _first_row(
                                client.query_profit_data(code=bs_code, year=year - 1, quarter=quarter)
                            )
                        chosen_quarter = (year, quarter)
                        break
            except Exception:
                return FinancialFetch(
                    provider="Baostock",
                    endpoint=self.endpoint,
                    availability=FactAvailability.UNAVAILABLE,
                    checked_at=checked_at,
                    error_code="request_failed",
                )
            finally:
                if logged_in:
                    try:
                        client.logout()
                    except Exception:
                        pass

        if chosen_quarter is None or (profit is None and balance is None):
            return FinancialFetch(
                provider="Baostock",
                endpoint=self.endpoint,
                availability=FactAvailability.EMPTY,
                checked_at=checked_at,
                error_code="empty_response",
            )

        anchor = profit or balance or growth or cashflow or {}
        stat_dt = _parse_date(anchor.get("statDate"))
        pub_dt = _parse_date(anchor.get("pubDate")) or stat_dt
        if stat_dt is None or pub_dt is None or stat_dt > checked_at or pub_dt > checked_at:
            return FinancialFetch(
                provider="Baostock",
                endpoint=self.endpoint,
                availability=FactAvailability.INVALID,
                checked_at=checked_at,
                error_code="invalid_response",
            )

        roe = _pct((profit or {}).get("roeAvg"))
        net_margin = _pct((profit or {}).get("npMargin"))
        gross_margin = _pct((profit or {}).get("gpMargin"))
        net_profit_yoy = _pct((growth or {}).get("YOYPNI"))
        if net_profit_yoy is None:
            net_profit_yoy = _pct((growth or {}).get("YOYNI"))
        debt_to_asset = _pct((balance or {}).get("liabilityToAsset"))
        current_ratio = _num((balance or {}).get("currentRatio"))
        quick_ratio = _num((balance or {}).get("quickRatio"))
        cash_ratio = _num((balance or {}).get("cashRatio"))

        # Compute revenue YoY strictly from same-quarter MBRevenue when both exist
        revenue_yoy: float | None = None
        curr_rev = _num((profit or {}).get("MBRevenue"))
        prev_rev = _num((prev_profit or {}).get("MBRevenue"))
        if curr_rev is not None and prev_rev is not None and abs(prev_rev) > 0:
            revenue_yoy = round((curr_rev - prev_rev) / abs(prev_rev) * 100.0, 4)

        # Compute operating cash flow from auditable CFO ratios when base exists
        ocf: float | None = None
        ocf_unit = "unknown"
        cfo_to_or = _num((cashflow or {}).get("CFOToOR"))
        cfo_to_np = _num((cashflow or {}).get("CFOToNP"))
        net_profit = _num((profit or {}).get("netProfit"))
        if cfo_to_or is not None and curr_rev is not None:
            ocf = round(cfo_to_or * curr_rev, 2)
            ocf_unit = "CNY"
        elif cfo_to_np is not None and net_profit is not None:
            ocf = round(cfo_to_np * net_profit, 2)
            ocf_unit = "CNY"

        display_values = (
            revenue_yoy, net_profit_yoy, roe, ocf, debt_to_asset,
            net_margin, gross_margin, current_ratio, quick_ratio, cash_ratio,
        )
        if not any(val is not None for val in display_values):
            return FinancialFetch(
                provider="Baostock",
                endpoint=self.endpoint,
                availability=FactAvailability.EMPTY,
                checked_at=checked_at,
                error_code="empty_response",
            )

        source_id = f"baostock-financial-{ts_code}-{stat_dt:%Y%m%d}"
        summary_parts = [
            f"{k}={v:g}"
            for k, v in (
                ("revenue_yoy", revenue_yoy),
                ("net_profit_yoy", net_profit_yoy),
                ("roe", roe),
                ("operating_cashflow", ocf),
                ("debt_to_asset", debt_to_asset),
                ("net_profit_margin", net_margin),
                ("gross_profit_margin", gross_margin),
                ("current_ratio", current_ratio),
                ("quick_ratio", quick_ratio),
                ("cash_ratio", cash_ratio),
            )
            if v is not None
        ]
        source = SourceReference(
            source_id=source_id,
            source_type="financial",
            title=f"Baostock 季报财务指标 {ts_code} · {stat_dt:%Y-%m-%d}",
            published_at=pub_dt,
            excerpt=(
                f"报告期 {stat_dt:%Y-%m-%d}（披露日 {pub_dt:%Y-%m-%d}）；"
                + "；".join(summary_parts)
                + f"；经营现金流口径={ocf_unit}。"
            ),
        )
        snapshot = FinancialSnapshot(
            report_period_end=stat_dt,
            published_at=pub_dt,
            source_id=source_id,
            revenue_yoy=revenue_yoy,
            net_profit_yoy=net_profit_yoy,
            roe=roe,
            operating_cashflow=ocf,
            operating_cashflow_unit=ocf_unit,
            debt_to_asset=debt_to_asset,
            net_profit_margin=net_margin,
            gross_profit_margin=gross_margin,
            current_ratio=current_ratio,
            quick_ratio=quick_ratio,
            cash_ratio=cash_ratio,
            source_verified=True,
        )
        return FinancialFetch(
            provider="Baostock",
            endpoint=self.endpoint,
            availability=FactAvailability.AVAILABLE,
            checked_at=checked_at,
            snapshot=snapshot,
            source=source,
        )
