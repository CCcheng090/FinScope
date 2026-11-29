"""Verified AKShare mappings for source-backed non-financial facts."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from finscope.models import SourceReference
from finscope.research import FactAvailability, FactDomain, FinancialSnapshot, SourceStatus


class AKShareFactsError(RuntimeError):
    """Safe error for optional fact collection."""


def _number(value: object) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed == parsed else None  # NaN is not a verified fact.


def _first_known(*values: float | None) -> float | None:
    """Keep a verified zero instead of treating it as a missing value."""

    return next((value for value in values if value is not None), None)


class AKShareFactsProvider:
    """Fetch the latest AKShare non-financial indicator row on explicit refresh."""

    def __init__(self, *, client: Any | None = None) -> None:
        self._client = client

    def _client_or_import(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            import akshare
            self._client = akshare
            return self._client
        except Exception as exc:  # pragma: no cover - install dependent
            raise AKShareFactsError("AKShare is unavailable") from exc

    @staticmethod
    def _abstract_metrics(client: Any, ts_code: str, report_at: datetime) -> dict[str, float]:
        """Read optional ratios from the same report period without weakening core facts."""

        try:
            rows = client.stock_financial_abstract(symbol=ts_code[:6]).to_dict("records")
        except Exception:
            return {}
        labels = {
            "营业总收入增长率": "revenue_yoy",
            "归属母公司净利润增长率": "net_profit_yoy",
            "净资产收益率(ROE)": "roe",
            "每股经营现金流": "operating_cashflow",
            "资产负债率": "debt_to_asset",
            "毛利率": "gross_profit_margin",
            "销售净利率": "net_profit_margin",
            "流动比率": "current_ratio",
            "速动比率": "quick_ratio",
            "现金比率": "cash_ratio",
        }
        period_key = report_at.strftime("%Y%m%d")
        metrics: dict[str, float] = {}
        for row in rows:
            target = labels.get(str(row.get("指标") or "").strip())
            if target is None or target in metrics:
                continue
            value = _number(row.get(period_key))
            if value is not None:
                metrics[target] = value
        return metrics

    def nonfinancial_snapshot(
        self, ts_code: str, *, checked_at: datetime | None = None
    ) -> tuple[FinancialSnapshot | None, SourceReference | None, SourceStatus]:
        checked_at = checked_at or datetime.now()
        try:
            client = self._client_or_import()
            frame = client.stock_financial_analysis_indicator(
                symbol=ts_code[:6], start_year=str(checked_at.year - 2)
            )
            records = frame.to_dict("records")
            if not records:
                raise ValueError("empty response")
            row = max(records, key=lambda item: str(item.get("日期", "")))
            report_at = datetime.fromisoformat(str(row["日期"])[:10])
        except Exception:
            status = SourceStatus(
                ts_code=ts_code, domain=FactDomain.FINANCIAL, provider="AKShare",
                endpoint="stock_financial_analysis_indicator",
                availability=FactAvailability.UNAVAILABLE, checked_at=checked_at,
                error_code="request_failed",
            )
            return None, None, status
        source_id = f"akshare-financial-{ts_code}-{report_at:%Y%m%d}"
        abstract_metrics = self._abstract_metrics(client, ts_code, report_at)
        indicator_cash_ratio = _number(row.get("现金比率(%)"))
        values = {
            "revenue_yoy": _first_known(_number(row.get("主营业务收入增长率(%)")), abstract_metrics.get("revenue_yoy")),
            "net_profit_yoy": _first_known(_number(row.get("净利润增长率(%)")), abstract_metrics.get("net_profit_yoy")),
            "roe": _first_known(_number(row.get("净资产收益率(%)")), _number(row.get("加权净资产收益率(%)")), abstract_metrics.get("roe")),
            "operating_cashflow": _first_known(_number(row.get("每股经营性现金流(元)")), abstract_metrics.get("operating_cashflow")),
            "debt_to_asset": _first_known(_number(row.get("资产负债率(%)")), abstract_metrics.get("debt_to_asset")),
            "net_profit_margin": _first_known(abstract_metrics.get("net_profit_margin"), _number(row.get("销售净利率(%)"))),
            "gross_profit_margin": _first_known(abstract_metrics.get("gross_profit_margin"), _number(row.get("销售毛利率(%)"))),
            "current_ratio": _first_known(abstract_metrics.get("current_ratio"), _number(row.get("流动比率"))),
            "quick_ratio": _first_known(abstract_metrics.get("quick_ratio"), _number(row.get("速动比率"))),
            "cash_ratio": _first_known(abstract_metrics.get("cash_ratio"), indicator_cash_ratio / 100 if indicator_cash_ratio is not None else None),
        }
        source = SourceReference(
            source_id=source_id, source_type="financial",
            title=f"AKShare 财务指标 {ts_code} · {report_at:%Y-%m-%d}", published_at=checked_at,
            excerpt=("报告期 " + report_at.strftime("%Y-%m-%d") + "；"
                + "；".join(f"{key}={value:g}" for key, value in values.items() if value is not None)
                + "；经营现金流单位为元/股；补充比率来自同报告期财务摘要。"),
        )
        snapshot = FinancialSnapshot(
            report_period_end=report_at, published_at=checked_at, source_id=source_id,
            operating_cashflow_unit="CNY/share",
            **values,
        )
        status = SourceStatus(
            ts_code=ts_code, domain=FactDomain.FINANCIAL, provider="AKShare",
            endpoint="stock_financial_analysis_indicator+stock_financial_abstract", availability=FactAvailability.AVAILABLE,
            checked_at=checked_at, as_of=report_at, source_ids=(source_id,),
        )
        return snapshot, source, status
