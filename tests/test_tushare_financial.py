from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from finscope.research import FactAvailability
from finscope.services import TushareFinancialProvider


NOW = datetime(2026, 7, 25)


class Client:
    def __init__(self, indicators=None, cashflows=None, error=None):
        self.indicators = indicators or []
        self.cashflows = cashflows or []
        self.error = error

    def fina_indicator(self, **kwargs):
        if self.error:
            raise self.error
        return pd.DataFrame(self.indicators)

    def cashflow(self, **kwargs):
        if self.error:
            raise self.error
        return pd.DataFrame(self.cashflows)


def complete_client() -> Client:
    return Client(
        indicators=[{
            "ts_code": "600519.SH", "end_date": "20260630", "ann_date": "20260720",
            "roe": 12, "or_yoy": 15, "netprofit_yoy": 18, "debt_to_assets": 45,
        }],
        cashflows=[{
            "ts_code": "600519.SH", "end_date": "20260630", "ann_date": "20260720",
            "n_cashflow_act": 1000000,
        }],
    )


def test_tushare_financial_maps_same_period_and_total_cashflow_unit() -> None:
    result = TushareFinancialProvider(client=complete_client()).fetch_financial("600519.SH", checked_at=NOW)

    assert result.availability is FactAvailability.AVAILABLE
    assert result.snapshot.operating_cashflow == 1000000
    assert result.snapshot.operating_cashflow_unit == "CNY"
    assert result.snapshot.published_at == datetime(2026, 7, 20)
    assert result.snapshot.source_id == result.source.source_id
    assert "经营现金流净额 1e+06 元" in result.source.excerpt


@pytest.mark.parametrize(
    ("client", "availability"),
    [
        (Client(), FactAvailability.EMPTY),
        (Client(error=RuntimeError("token=must-not-leak")), FactAvailability.UNAVAILABLE),
        (Client(
            indicators=[{"end_date": "20260630", "ann_date": "20260720", "roe": float("nan"), "or_yoy": 1, "netprofit_yoy": 1, "debt_to_assets": 1}],
            cashflows=[{"end_date": "20260630", "n_cashflow_act": 1}],
        ), FactAvailability.INVALID),
        (Client(
            indicators=[{"end_date": "20260630", "ann_date": "20260720", "roe": 1, "or_yoy": 1, "netprofit_yoy": 1, "debt_to_assets": 1}],
            cashflows=[{"end_date": "20260331", "n_cashflow_act": 1}],
        ), FactAvailability.INVALID),
    ],
)
def test_tushare_financial_failures_are_safe_and_never_partial(client, availability) -> None:
    result = TushareFinancialProvider(client=client).fetch_financial("600519.SH", checked_at=NOW)

    assert result.availability is availability
    assert result.snapshot is None and result.source is None
    assert "must-not-leak" not in str(result)
