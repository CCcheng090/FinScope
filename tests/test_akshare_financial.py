from __future__ import annotations

from datetime import datetime

import pandas as pd

from finscope.models import SourceReference
from finscope.research import (
    FactAvailability,
    FactDomain,
    FinancialSnapshot,
    SourceStatus,
)
from finscope.services import AKShareFinancialProvider


NOW = datetime(2026, 7, 25)
CODE = "600519.SH"


class FakeAKShare:
    def stock_financial_analysis_indicator(self, **kwargs):
        assert kwargs == {"symbol": "600519", "start_year": "2024"}
        return pd.DataFrame(
            [
                {
                    "日期": "2026-06-30",
                    "主营业务收入增长率(%)": 15,
                    "净利润增长率(%)": 18,
                    "净资产收益率(%)": 12,
                    "每股经营性现金流(元)": 3.5,
                    "资产负债率(%)": 45,
                }
            ]
        )

    def stock_financial_abstract(self, **kwargs):
        assert kwargs == {"symbol": "600519"}
        return pd.DataFrame(
            [
                {"选项": "盈利能力", "指标": "毛利率", "20260630": 0.0},
                {"选项": "盈利能力", "指标": "销售净利率", "20260630": 18.6},
                {"选项": "偿债能力", "指标": "流动比率", "20260630": 1.8},
                {"选项": "偿债能力", "指标": "速动比率", "20260630": 1.4},
                {"选项": "偿债能力", "指标": "现金比率", "20260630": 0.7},
            ]
        )


def test_adapter_reuses_akshare_mapping_and_returns_unified_fetch() -> None:
    result = AKShareFinancialProvider(client=FakeAKShare()).fetch_financial(
        CODE, checked_at=NOW
    )

    assert result.provider == "AKShare"
    assert result.endpoint == "stock_financial_analysis_indicator+stock_financial_abstract"
    assert result.availability is FactAvailability.AVAILABLE
    assert result.snapshot is not None
    assert result.snapshot.operating_cashflow == 3.5
    assert result.snapshot.operating_cashflow_unit == "CNY/share"
    assert result.snapshot.net_profit_margin == 18.6
    assert result.snapshot.gross_profit_margin == 0.0
    assert result.snapshot.current_ratio == 1.8
    assert result.snapshot.quick_ratio == 1.4
    assert result.snapshot.cash_ratio == 0.7
    assert result.source is not None
    assert result.snapshot.source_id == result.source.source_id


class AbstractFallbackAKShare:
    def stock_financial_analysis_indicator(self, **kwargs):
        assert kwargs == {"symbol": "600519", "start_year": "2024"}
        return pd.DataFrame([
            {
                "日期": "2026-06-30",
                "主营业务收入增长率(%)": None,
                "净利润增长率(%)": None,
                "净资产收益率(%)": None,
                "加权净资产收益率(%)": None,
                "每股经营性现金流(元)": None,
                "资产负债率(%)": None,
            }
        ])

    def stock_financial_abstract(self, **kwargs):
        assert kwargs == {"symbol": "600519"}
        return pd.DataFrame([
            {"选项": "成长能力", "指标": "营业总收入增长率", "20260630": 12.5, "20251231": 99.0},
            {"选项": "成长能力", "指标": "归属母公司净利润增长率", "20260630": 18.2, "20251231": 99.0},
            {"选项": "盈利能力", "指标": "净资产收益率(ROE)", "20260630": 8.1, "20251231": 99.0},
            {"选项": "每股指标", "指标": "每股经营现金流", "20260630": 1.3, "20251231": 99.0},
            {"选项": "偿债能力", "指标": "资产负债率", "20260630": 46.0, "20251231": 99.0},
        ])


def test_adapter_fills_strict_scoring_fields_from_same_period_abstract() -> None:
    result = AKShareFinancialProvider(client=AbstractFallbackAKShare()).fetch_financial(
        CODE, checked_at=NOW
    )

    assert result.availability is FactAvailability.AVAILABLE
    assert result.snapshot is not None
    assert result.snapshot.revenue_yoy == 12.5
    assert result.snapshot.net_profit_yoy == 18.2
    assert result.snapshot.roe == 8.1
    assert result.snapshot.operating_cashflow == 1.3
    assert result.snapshot.debt_to_asset == 46.0


class RaisingFactsProvider:
    def nonfinancial_snapshot(self, ts_code: str, *, checked_at: datetime):
        raise RuntimeError("secret provider detail")


def test_adapter_converts_provider_exception_to_safe_unavailable() -> None:
    result = AKShareFinancialProvider(
        facts_provider=RaisingFactsProvider()  # type: ignore[arg-type]
    ).fetch_financial(CODE, checked_at=NOW)

    assert result.availability is FactAvailability.UNAVAILABLE
    assert result.error_code == "request_failed"
    assert result.snapshot is None and result.source is None


class EmptyFactsProvider:
    def nonfinancial_snapshot(self, ts_code: str, *, checked_at: datetime):
        return None, None, SourceStatus(
            ts_code=ts_code,
            domain=FactDomain.FINANCIAL,
            provider="AKShare",
            endpoint="stock_financial_analysis_indicator",
            availability=FactAvailability.EMPTY,
            checked_at=checked_at,
            error_code="empty_response",
        )


def test_adapter_preserves_explicit_empty_status_without_evidence() -> None:
    result = AKShareFinancialProvider(
        facts_provider=EmptyFactsProvider()  # type: ignore[arg-type]
    ).fetch_financial(CODE, checked_at=NOW)

    assert result.availability is FactAvailability.EMPTY
    assert result.error_code == "empty_response"
    assert result.snapshot is None and result.source is None


class InvalidFactsProvider:
    def __init__(self, *, future: bool = False) -> None:
        self.future = future

    def nonfinancial_snapshot(self, ts_code: str, *, checked_at: datetime):
        report_at = datetime(2026, 8, 1) if self.future else datetime(2026, 6, 30)
        source_id = "akshare-financial-test"
        source = SourceReference(
            source_id=source_id,
            source_type="financial",
            title="AKShare",
            published_at=checked_at,
        )
        snapshot = FinancialSnapshot(
            report_period_end=report_at,
            published_at=checked_at,
            source_id=source_id,
            revenue_yoy=15,
            net_profit_yoy=None,
            roe=12,
            operating_cashflow=3.5,
            operating_cashflow_unit="CNY/share",
            debt_to_asset=45,
        )
        status = SourceStatus(
            ts_code=ts_code,
            domain=FactDomain.FINANCIAL,
            provider="AKShare",
            endpoint="stock_financial_analysis_indicator",
            availability=FactAvailability.AVAILABLE,
            checked_at=checked_at,
            as_of=report_at,
            source_ids=(source_id,),
        )
        return snapshot, source, status


def test_adapter_keeps_incomplete_source_backed_snapshot_for_display() -> None:
    result = AKShareFinancialProvider(
        facts_provider=InvalidFactsProvider()  # type: ignore[arg-type]
    ).fetch_financial(CODE, checked_at=NOW)

    assert result.availability is FactAvailability.AVAILABLE
    assert result.error_code is None
    assert result.snapshot is not None and result.source is not None
    assert result.snapshot.net_profit_yoy is None


def test_adapter_rejects_future_report_to_prevent_lookahead() -> None:
    result = AKShareFinancialProvider(
        facts_provider=InvalidFactsProvider(future=True)  # type: ignore[arg-type]
    ).fetch_financial(CODE, checked_at=NOW)

    assert result.availability is FactAvailability.INVALID
    assert result.error_code == "invalid_response"
