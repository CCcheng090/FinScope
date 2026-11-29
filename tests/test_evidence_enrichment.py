from __future__ import annotations

from datetime import datetime

import pandas as pd

from finscope.agents.evidence_enrichment import AKShareEvidenceEnricher
from finscope.models import EventType, StockEvent


class FakeAKShareEvidence:
    def stock_individual_info_em(self, *, symbol: str) -> pd.DataFrame:
        assert symbol == "000001"
        return pd.DataFrame([
            {"item": "行业", "value": "银行"},
            {"item": "市盈率-动态", "value": "5.2"},
        ])

    def stock_news_em(self, *, symbol: str) -> pd.DataFrame:
        assert symbol == "000001"
        return pd.DataFrame([
            {"新闻标题": "测试公告", "新闻内容": "这是可核对的新闻摘要", "发布时间": "2026-07-21 09:30:00"},
        ])


def test_akshare_evidence_enricher_creates_traceable_financial_and_news_sources() -> None:
    event = StockEvent(
        event_id="price-000001.SZ-2026-07-21", ts_code="000001.SZ", name="平安银行",
        event_type=EventType.PRICE_ANOMALY, occurred_at=datetime(2026, 7, 21),
        trigger_reason="涨幅异常", source_ids=["tushare-daily-000001.SZ-20260721"],
    )

    sources = AKShareEvidenceEnricher(client=FakeAKShareEvidence()).enrich(event)

    assert [source.source_type for source in sources] == ["financial", "news"]
    assert sources[0].source_id == "akshare-financial-price-000001.SZ-2026-07-21"
    assert "市盈率-动态: 5.2" in sources[0].excerpt
    assert sources[1].source_id.endswith("-1")
    assert "测试公告" in sources[1].title
