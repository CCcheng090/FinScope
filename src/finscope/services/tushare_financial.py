"""Permission-safe Tushare financial fact provider for P1 refreshes."""

from __future__ import annotations

from datetime import datetime
from math import isfinite
from typing import Any

from finscope.models import SourceReference
from finscope.research import FactAvailability, FinancialSnapshot

from .financial_refresh import FinancialFetch


class TushareFinancialProvider:
    def __init__(self, *, client: Any) -> None:
        self.client = client

    def fetch_financial(self, ts_code: str, *, checked_at: datetime) -> FinancialFetch:
        try:
            indicators = self.client.fina_indicator(
                ts_code=ts_code,
                fields="ts_code,end_date,ann_date,roe,or_yoy,netprofit_yoy,debt_to_assets,netprofit_margin,grossprofit_margin,current_ratio,quick_ratio,cash_ratio",
            ).to_dict("records")
            cashflows = self.client.cashflow(
                ts_code=ts_code, fields="ts_code,end_date,ann_date,n_cashflow_act",
            ).to_dict("records")
        except Exception:
            return FinancialFetch("Tushare", "fina_indicator+cashflow", FactAvailability.UNAVAILABLE, checked_at, error_code="request_failed")
        if not indicators or not cashflows:
            return FinancialFetch("Tushare", "fina_indicator+cashflow", FactAvailability.EMPTY, checked_at, error_code="empty_response")
        try:
            eligible = [
                row for row in indicators
                if datetime.strptime(str(row["ann_date"]), "%Y%m%d") <= checked_at
                and datetime.strptime(str(row["end_date"]), "%Y%m%d") <= checked_at
            ]
            latest = max(eligible, key=lambda row: str(row["end_date"]))
            matching_cash = [
                row for row in cashflows
                if str(row.get("end_date")) == str(latest["end_date"])
                and datetime.strptime(str(row["ann_date"]), "%Y%m%d") <= checked_at
            ]
            cash = max(matching_cash, key=lambda row: str(row["ann_date"]))
            values = {
                "revenue_yoy": float(latest["or_yoy"]), "net_profit_yoy": float(latest["netprofit_yoy"]),
                "roe": float(latest["roe"]), "operating_cashflow": float(cash["n_cashflow_act"]),
                "debt_to_asset": float(latest["debt_to_assets"]),
                "net_profit_margin": float(latest["netprofit_margin"]) if latest.get("netprofit_margin") is not None else None,
                "gross_profit_margin": float(latest["grossprofit_margin"]) if latest.get("grossprofit_margin") is not None else None,
                "current_ratio": float(latest["current_ratio"]) if latest.get("current_ratio") is not None else None,
                "quick_ratio": float(latest["quick_ratio"]) if latest.get("quick_ratio") is not None else None,
                "cash_ratio": float(latest["cash_ratio"]) if latest.get("cash_ratio") is not None else None,
            }
            report_at = datetime.strptime(str(latest["end_date"]), "%Y%m%d")
            published_at = max(
                datetime.strptime(str(latest["ann_date"]), "%Y%m%d"),
                datetime.strptime(str(cash["ann_date"]), "%Y%m%d"),
            )
            if not all(value is None or isfinite(value) for value in values.values()):
                raise ValueError("non-finite value")
        except (KeyError, TypeError, ValueError, StopIteration):
            return FinancialFetch("Tushare", "fina_indicator+cashflow", FactAvailability.INVALID, checked_at, error_code="invalid_response")
        source_id = f"tushare-financial-{ts_code}-{report_at:%Y%m%d}"
        source = SourceReference(source_id=source_id, source_type="financial", title=f"Tushare 财务指标 {ts_code} · {report_at:%Y-%m-%d}", published_at=published_at, excerpt=f"报告期 {report_at:%Y-%m-%d}；营收同比 {values['revenue_yoy']:g}%；净利润同比 {values['net_profit_yoy']:g}%；ROE {values['roe']:g}%；经营现金流净额 {values['operating_cashflow']:g} 元；资产负债率 {values['debt_to_asset']:g}%。")
        return FinancialFetch("Tushare", "fina_indicator+cashflow", FactAvailability.AVAILABLE, checked_at, FinancialSnapshot(report_period_end=report_at, published_at=published_at, source_id=source_id, operating_cashflow_unit="CNY", **values), source)
