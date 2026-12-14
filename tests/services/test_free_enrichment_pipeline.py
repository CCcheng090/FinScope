"""TDD tests for free data combination: CNINFO announcements, AKShare 1.20+ money flow,
pre-brief financial+market+soft-risk enrichment, and Tencent-first spot ordering."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

import pandas as pd

from finscope.config import Settings
from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.research import (
    FactAvailability,
    FactorStatus,
    IndustryKind,
    IndustryProfile,
    ValuationSnapshot,
    build_scorecard,
)
from finscope.services.actions import ActionService
from finscope.services.akshare_market_facts import AKShareMarketFactsProvider
from finscope.services.fast_market_sync import FastMarketSyncService, MarketBatchClients
from finscope.services.technical_research_facts import AKShareMoneyFlowAdapter
from finscope.storage import SQLiteRepository


def test_announcements_fall_through_to_cninfo_when_today_daily_feed_has_no_match() -> None:
    """Today's market-wide notice list is usually empty for a single stock; CNINFO covers 90 days."""

    class _Client:
        def stock_individual_notice_report(self, **_kwargs):
            raise AttributeError("removed")

        def stock_notice_report(self, **_kwargs):
            return pd.DataFrame([{"代码": "000001", "公告标题": "别家公告", "公告日期": "2026-12-08"}])

        def stock_zh_a_disclosure_report_cninfo(self, *, symbol: str, market: str, start_date: str, end_date: str):
            assert symbol == "002131"
            assert market == "沪深京"
            return pd.DataFrame([{
                "代码": "002131",
                "公告标题": "关于回购公司股份的进展公告",
                "公告时间": "2026-12-02 18:00:00",
                "公告链接": "https://www.cninfo.com.cn/new/disclosure/detail?announcementId=123",
            }])

    now = datetime(2026, 12, 9, 0, 15)
    result = AKShareMarketFactsProvider(client=_Client()).fetch_announcements("002131.SZ", checked_at=now)

    assert result.status.availability is FactAvailability.AVAILABLE
    assert result.status.endpoint == "stock_zh_a_disclosure_report_cninfo"
    assert len(result.events) == 1
    assert str(result.sources[0].url) == "https://www.cninfo.com.cn/new/disclosure/detail?announcementId=123"


def test_akshare_money_flow_adapter_supports_renamed_hist_em_endpoint() -> None:
    class _NewAKShare:
        def stock_fund_flow_individual_hist_em(self, *, symbol: str, market: str):
            assert symbol == "002131"
            assert market == "sz"
            return pd.DataFrame([
                {"日期": f"2026-12-0{d}", "主力净流入-净额": 1000000.0 * d, "大单净流入-净额": 500000.0, "超大单净流入-净额": 500000.0}
                for d in range(1, 6)
            ])

    now = datetime(2026, 12, 9, 0, 15)
    flow = AKShareMoneyFlowAdapter(client=_NewAKShare()).fetch("002131.SZ", checked_at=now)

    assert flow.coverage == "可用"
    assert flow.endpoint == "stock_fund_flow_individual_hist_em"
    assert flow.main_net_inflow == 5_000_000.0
    assert flow.main_net_inflow_5d == 15_000_000.0


def test_generate_research_enrich_if_needed_fetches_missing_financial_and_events_even_without_tushare(monkeypatch, tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "enrich.sqlite3")
    now = datetime(2026, 12, 8, 15, 0)
    repo.upsert_securities_and_directory([Security(ts_code="002131.SZ", name="利欧股份")])
    repo.upsert_sources([SourceReference(source_id="src-bar", source_type="market", title="日线", published_at=now)])
    bars = [DailyBar(ts_code="002131.SZ", traded_at=now, open=3.0, high=3.2, low=2.9, close=3.1, volume=100000, source_id="src-bar")]
    repo.upsert_daily_bars(bars)
    repo.save_scorecards([
        build_scorecard(ts_code="002131.SZ", as_of=now, industry_kind=IndustryKind.NON_FINANCIAL, bars=bars)
    ])

    called: list[str] = []

    class _Context:
        event = object()
        sources = ()
        def boundary(self): return object()

    class _Workflow:
        def invoke(self, *_args, **_kwargs): return object()

    import finscope.services.scorecard_research as scorecard_research
    monkeypatch.setattr(scorecard_research, "build_scorecard_research_context", lambda *_args, **_kwargs: _Context())
    monkeypatch.setattr(repo, "save_scorecard_research_run", lambda *_args, **_kwargs: "run-enriched-1")

    service = ActionService(
        repo,
        Settings(database_path=tmp_path / "enrich.sqlite3", tushare_token=None, llm_api_key="key", llm_enabled=True),
        workflow_factory=_Workflow,
        money_flow_collector=lambda ts_code, checked_at: SimpleNamespace(
            coverage="未覆盖", provider=None, endpoint=None, checked_at=checked_at,
            as_of=None, unit=None, main_net_inflow=None, main_net_inflow_5d=None,
            large_order_net_inflow=None, extra_large_order_net_inflow=None, source=None, data_gap="未覆盖",
            as_facts=lambda: SimpleNamespace(coverage="未覆盖", provider=None, as_of=None, unit=None, main_net_inflow=None, main_net_inflow_5d=None, large_order_net_inflow=None, extra_large_order_net_inflow=None, source_id=None, data_gap="未覆盖"),
        ),
    )
    monkeypatch.setattr(service, "_refresh_financial", lambda code: called.append(f"financial:{code}") or {"cache_state": "refreshed"})
    monkeypatch.setattr(service, "_refresh_market_facts", lambda code, **_kw: called.append(f"market:{code}") or {"events_written": 1})
    monkeypatch.setattr(service, "_refresh_soft_risk_facts", lambda code: called.append(f"soft_risk:{code}") or {"soft_risk_source_status_count": 3})
    monkeypatch.setattr(service, "_recalculate_refreshed_scorecard", lambda entry: called.append(f"recalc:{entry.ts_code}"))

    outcome = service.generate_research("002131.SZ", enrich_if_needed=True)

    assert outcome.status == "succeeded"
    assert "financial:002131.SZ" in called
    assert "market:002131.SZ" in called
    assert "soft_risk:002131.SZ" in called
    assert "recalc:002131.SZ" in called


def test_fast_market_sync_prefers_tencent_spot_before_eastmoney_to_avoid_push2_ban(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "spot.sqlite3")
    calls: list[str] = []

    class _AK:
        def stock_zh_a_spot_tx(self):
            calls.append("tx")
            return pd.DataFrame([{"code": "sz002131", "name": "利欧股份", "zxj": 3.1, "zdf": 2.5, "volume": 10000, "turnover": 31000000}])

        def stock_zh_a_spot_em(self):
            calls.append("em")
            raise AssertionError("Eastmoney push2 should not be called when Tencent spot succeeds")

    svc = FastMarketSyncService(
        repo,
        Settings(database_path=tmp_path / "spot.sqlite3"),
        clients=MarketBatchClients(akshare_module=_AK()),
    )
    quotes, provider = svc._fetch_full_market_spot(datetime(2026, 12, 9, 0, 15), [])

    assert calls == ["tx"]
    assert provider == "AKShare·腾讯"
    assert "002131.SZ" in quotes


def test_cached_peer_valuation_enrichment_produces_scoring_safe_percentiles_and_rejects_stale_peers(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "cached_peers.sqlite3")
    as_of = datetime(2026, 12, 8, 15, 0)
    checked_at = datetime(2026, 12, 9, 0, 30)
    repo.upsert_sources([
        SourceReference(source_id="src-ind", source_type="market", title="行业分类", published_at=as_of),
        SourceReference(source_id="src-val", source_type="market", title="估值快照", published_at=as_of),
    ])

    # Target + 10 fresh verified peers in the same industry ("互联网")
    repo.save_industry_profile(IndustryProfile(
        ts_code="002131.SZ", industry_name="互联网", industry_kind=IndustryKind.NON_FINANCIAL,
        source_id="src-ind", updated_at=as_of, source_verified=True,
    ))
    repo.save_valuation_snapshot(ValuationSnapshot(
        ts_code="002131.SZ", as_of=checked_at, source_ids=("src-val",),
        pe_ttm=25.0, pb=2.5, source_verified=True,
    ))
    for i in range(1, 11):
        code = f"3000{i:02d}.SZ"
        repo.save_industry_profile(IndustryProfile(
            ts_code=code, industry_name="互联网", industry_kind=IndustryKind.NON_FINANCIAL,
            source_id="src-ind", updated_at=as_of, source_verified=True,
        ))
        repo.save_valuation_snapshot(ValuationSnapshot(
            ts_code=code, as_of=as_of, source_ids=("src-val",),
            pe_ttm=10.0 + i * 5.0, pb=1.0 + i * 0.5,
            industry_name="互联网",
            industry_pe_percentile=round(i / 10, 4),
            industry_pb_percentile=round(i / 10, 4),
            pe_peer_count=10,
            pb_peer_count=10,
            valuation_method="sina_hq_node_exact_industry",
            valuation_method_version="v1",
            peer_evidence_source_id="src-val",
            source_verified=True,
        ))

    service = ActionService(repo, Settings(database_path=tmp_path / "cached_peers.sqlite3"))
    result = service._enrich_valuation_from_cached_peers("002131.SZ", as_of=as_of, checked_at=checked_at)

    assert result is not None
    assert result.status.availability is FactAvailability.AVAILABLE
    assert result.snapshot is not None
    assert result.snapshot.industry_name == "互联网"
    assert result.snapshot.pe_peer_count == 10
    assert result.snapshot.pb_peer_count == 10
    assert result.snapshot.industry_pe_percentile == 0.3
    assert result.snapshot.industry_pb_percentile == 0.3
    assert result.snapshot.valuation_method == "sina_hq_node_exact_industry"
    assert result.snapshot.peer_evidence_source_id == result.source.source_id

    # Verify build_scorecard accepts the enriched snapshot as AVAILABLE (no lookahead / valid contract)
    card = build_scorecard(
        ts_code="002131.SZ",
        as_of=as_of,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=[DailyBar(ts_code="002131.SZ", traded_at=as_of, open=3.0, high=3.2, low=2.9, close=3.1, volume=100000, source_id="src-val")],
        valuation_snapshot=result.snapshot,
    )
    assert card.factor_statuses["valuation"] is FactorStatus.AVAILABLE
    assert card.factor_scores["valuation"] == 70.0

    # Stale (>10d) peers must be rejected rather than silently scored
    stale_result = service._enrich_valuation_from_cached_peers(
        "002131.SZ", as_of=as_of + timedelta(days=20), checked_at=checked_at,
    )
    assert stale_result is None

