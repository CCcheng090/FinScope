from __future__ import annotations

from datetime import datetime

import pandas as pd

from finscope.data.akshare_facts import AKShareFactsProvider
from finscope.research import FactAvailability


class FakeAKShare:
    def stock_financial_analysis_indicator(self, **kwargs):
        assert kwargs["symbol"] == "600519"
        return pd.DataFrame([{
            "日期": "2026-06-30", "主营业务收入增长率(%)": 15,
            "净利润增长率(%)": 18, "净资产收益率(%)": 12,
            "每股经营性现金流(元)": 3.5, "资产负债率(%)": 45,
        }])


def test_akshare_nonfinancial_mapping_preserves_per_share_cashflow_unit() -> None:
    snapshot, source, status = AKShareFactsProvider(client=FakeAKShare()).nonfinancial_snapshot(
        "600519.SH", checked_at=datetime(2026, 7, 25)
    )

    assert status.availability is FactAvailability.AVAILABLE
    assert snapshot is not None and snapshot.operating_cashflow == 3.5
    assert source is not None and "元/股" in source.excerpt
    assert snapshot.source_id == source.source_id
