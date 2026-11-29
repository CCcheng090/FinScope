from __future__ import annotations

from datetime import datetime

import pandas as pd

from finscope.research import FactAvailability, IndustryKind
from finscope.services.akshare_market_facts import AKShareMarketFactsProvider


NOW = datetime(2026, 7, 25, 18, 0)


class FakeAKShare:
    def stock_individual_info_em(self, **kwargs):
        assert kwargs == {"symbol": "600519"}
        return pd.DataFrame([
            {"item": "行业", "value": "白酒"},
            {"item": "市盈率(TTM)", "value": "21.5"},
            {"item": "市盈率-动态", "value": "19.8"},
            {"item": "市净率", "value": 7.2},
        ])

    def stock_notice_report(self, **kwargs):
        assert kwargs == {"symbol": "全部", "date": "20260725"}
        return pd.DataFrame([
            {
                "代码": "600519", "公告标题": "2026年半年度报告",
                "公告类型": "定期报告", "公告日期": "2026-07-25",
                "网址": "https://example.com/notice/1",
            },
            {"代码": "000001", "公告标题": "其他公司公告", "公告日期": "2026-07-25"},
        ])

    def stock_news_em(self, **kwargs):
        assert kwargs == {"symbol": "600519"}
        return pd.DataFrame([{
            "新闻标题": "公司发布经营动态",
            "新闻内容": "这是新闻证据，不代表已验证硬风险。",
            "发布时间": "2026-07-25 10:30:00",
            "新闻链接": "https://example.com/news/1",
        }])


def test_profile_returns_industry_and_raw_unscored_valuation() -> None:
    result = AKShareMarketFactsProvider(client=FakeAKShare()).fetch_profile(
        "600519.SH", checked_at=NOW
    )

    assert result.industry is not None
    assert result.industry.industry_kind is IndustryKind.NON_FINANCIAL
    assert result.valuation is not None
    assert result.valuation.pe_ttm == 21.5
    assert result.valuation.pb == 7.2
    assert result.valuation.industry_pe_percentile is None
    assert result.valuation.industry_pb_percentile is None
    assert "动态PE=19.8（仅展示，不写入PE(TTM)）" in result.sources[0].excerpt
    assert "不得据此计算估值得分" in result.sources[0].excerpt
    assert all(status.availability is FactAvailability.AVAILABLE for status in result.statuses)


def test_financial_industry_is_classified_without_using_nonfinancial_template() -> None:
    class BankClient(FakeAKShare):
        def stock_individual_info_em(self, **kwargs):
            return pd.DataFrame([{"item": "行业", "value": "银行"}])

    result = AKShareMarketFactsProvider(client=BankClient()).fetch_profile(
        "600519.SH", checked_at=NOW
    )

    assert result.industry is not None
    assert result.industry.industry_kind is IndustryKind.FINANCIAL
    assert result.valuation is None
    assert result.statuses[1].availability is FactAvailability.EMPTY


def test_performance_forecast_adapter_returns_auditable_current_period_event() -> None:
    class ForecastClient:
        def stock_yjyg_em(self, *, date: str):
            assert date == "20260630"
            return pd.DataFrame([{
                "股票代码": "002354",
                "业绩变动": "预计2026年1-6月归母净利润盈利，同比增长48%。",
                "预告类型": "预增",
                "业绩变动原因": "主营业务改善。",
                "公告日期": "2026-07-15",
            }])

    result = AKShareMarketFactsProvider(client=ForecastClient()).fetch_performance_forecasts(
        "002354.SZ", checked_at=datetime(2026, 7, 27, 9, 30),
    )

    assert result.status.availability is FactAvailability.AVAILABLE
    assert result.events[0].kind == "performance_forecast"
    assert result.events[0].title.startswith("业绩预告：")
    assert result.sources[0].source_type == "announcement"


def test_official_announcement_is_filtered_and_source_backed() -> None:
    result = AKShareMarketFactsProvider(client=FakeAKShare()).fetch_announcements(
        "600519.SH", checked_at=NOW
    )

    assert result.status.availability is FactAvailability.AVAILABLE
    assert len(result.events) == len(result.sources) == 1
    assert result.events[0].kind == "company_announcement"
    assert result.events[0].source_id == result.sources[0].source_id
    assert result.sources[0].source_type == "announcement"
    assert result.events[0].severity is None


def test_cninfo_announcement_fallback_is_used_when_daily_notice_feed_fails() -> None:
    class FallbackClient(FakeAKShare):
        def stock_notice_report(self, **_kwargs):
            raise ConnectionError("daily feed unavailable")

        def stock_zh_a_disclosure_report_cninfo(self, **kwargs):
            assert kwargs["symbol"] == "600519"
            return pd.DataFrame([{
                "代码": "600519", "公告标题": "2026年半年度业绩预告",
                "公告时间": "2026-07-25", "公告链接": "https://example.com/cninfo/1",
            }])

    result = AKShareMarketFactsProvider(client=FallbackClient()).fetch_announcements(
        "600519.SH", checked_at=NOW,
    )

    assert result.status.availability is FactAvailability.AVAILABLE
    assert result.status.endpoint == "stock_zh_a_disclosure_report_cninfo"
    assert result.events[0].kind == "company_announcement"


def test_news_is_evidence_only_and_never_becomes_hard_risk() -> None:
    result = AKShareMarketFactsProvider(client=FakeAKShare()).fetch_news(
        "600519.SH", checked_at=NOW
    )

    assert result.status.availability is FactAvailability.AVAILABLE
    assert result.events[0].kind == "company_news"
    assert result.events[0].severity is None
    assert result.sources[0].source_type == "news"
    assert not hasattr(result, "hard_risks")


def test_endpoint_failure_and_invalid_rows_have_distinct_safe_statuses() -> None:
    class BrokenClient(FakeAKShare):
        def stock_news_em(self, **kwargs):
            raise ConnectionError("secret provider detail")

        def stock_notice_report(self, **kwargs):
            return pd.DataFrame([{"代码": "600519", "公告标题": "缺少日期"}])

    provider = AKShareMarketFactsProvider(client=BrokenClient())
    news = provider.fetch_news("600519.SH", checked_at=NOW)
    announcements = provider.fetch_announcements("600519.SH", checked_at=NOW)

    assert news.status.availability is FactAvailability.UNAVAILABLE
    assert news.status.error_code == "request_failed"
    assert news.status.source_ids == ()
    assert announcements.status.availability is FactAvailability.INVALID
    assert announcements.status.error_code == "invalid_response"
    assert announcements.events == announcements.sources == ()


def test_no_matching_announcement_is_empty_not_verified_absent_risk() -> None:
    class NoMatchClient(FakeAKShare):
        def stock_notice_report(self, **kwargs):
            return pd.DataFrame([{
                "代码": "000001", "公告标题": "其他公司公告", "公告日期": "2026-07-25"
            }])

    result = AKShareMarketFactsProvider(client=NoMatchClient()).fetch_announcements(
        "600519.SH", checked_at=NOW
    )

    assert result.status.availability is FactAvailability.EMPTY
    assert result.status.source_ids == ()
    assert result.events == ()


def test_dynamic_pe_is_not_mislabeled_as_pe_ttm() -> None:
    class DynamicOnlyClient(FakeAKShare):
        def stock_individual_info_em(self, **kwargs):
            return pd.DataFrame([
                {"item": "行业", "value": "软件开发"},
                {"item": "市盈率-动态", "value": 31.2},
            ])

    result = AKShareMarketFactsProvider(client=DynamicOnlyClient()).fetch_profile(
        "600519.SH", checked_at=NOW
    )

    assert result.industry is not None
    assert result.valuation is None
    assert result.statuses[1].availability is FactAvailability.EMPTY
    assert "动态PE=31.2（仅展示，不写入PE(TTM)）" in result.sources[0].excerpt


def test_future_dated_news_is_rejected_as_invalid_provider_data() -> None:
    class FutureNewsClient(FakeAKShare):
        def stock_news_em(self, **kwargs):
            return pd.DataFrame([{
                "新闻标题": "未来新闻", "发布时间": "2026-07-26 09:00:00"
            }])

    result = AKShareMarketFactsProvider(client=FutureNewsClient()).fetch_news(
        "600519.SH", checked_at=NOW
    )

    assert result.events == ()
    assert result.status.availability is FactAvailability.INVALID


def test_invalid_table_is_not_mislabeled_as_network_unavailable() -> None:
    class InvalidTableClient(FakeAKShare):
        def stock_individual_info_em(self, **kwargs):
            return object()

        def stock_news_em(self, **kwargs):
            return object()

    provider = AKShareMarketFactsProvider(client=InvalidTableClient())
    profile = provider.fetch_profile("600519.SH", checked_at=NOW)
    news = provider.fetch_news("600519.SH", checked_at=NOW)

    assert all(status.availability is FactAvailability.INVALID for status in profile.statuses)
    assert all(status.error_code == "invalid_response" for status in profile.statuses)
    assert news.status.availability is FactAvailability.INVALID
    assert news.status.error_code == "invalid_response"
