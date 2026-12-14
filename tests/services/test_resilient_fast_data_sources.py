"""Unit tests for resilient HTTP, Tencent batch valuation, Eastmoney datacenter
financials/forecasts, Sina money flow fallback, and WarmupCoordinator freshness."""

from __future__ import annotations

from datetime import datetime, timedelta
import io

import pytest

from finscope.config import Settings
from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.research import (
    AttentionRating,
    FactAvailability,
    FactorStatus,
    FinancialSnapshot,
    IndustryKind,
    IndustryProfile,
    ValuationSnapshot,
    build_scorecard,
)
from finscope.services.eastmoney_datacenter_financial import (
    EastmoneyDatacenterFinancialProvider,
    fetch_market_financials_batch,
    fetch_performance_forecasts_batch,
)
from finscope.services.fast_market_sync import (
    FastMarketSyncService,
    MarketBatchClients,
    WarmupCoordinator,
    rebuild_screener_from_cache,
)
from finscope.services.http_resilience import (
    CircuitBreaker,
    ResilientHttpError,
    fetch_text_resilient,
)
from finscope.services.technical_research_facts import (
    SinaMoneyFlowAdapter,
    collect_money_flow,
)
from finscope.services.tencent_valuation_universe import (
    TencentValuationUniverseProvider,
    parse_tencent_batch_payload,
)
from finscope.services.tushare_valuation_enrichment import TushareValuationEnrichmentService
from finscope.storage import SQLiteRepository


def _build_tencent_line(
    symbol: str,
    name: str,
    *,
    price: float = 100.0,
    prev: float = 98.0,
    pct: float = 2.04,
    vol: float = 12345.0,
    amount_wan: float = 123456.0,
    turnover: float = 1.5,
    pe: float = 20.5,
    pb: float = 3.2,
    pe_static: float = 21.0,
    ts_str: str = "20261209150000",
) -> str:
    code6 = symbol[2:]
    fields = ["0"] * 56
    fields[1] = name
    fields[2] = code6
    fields[3] = str(price)
    fields[4] = str(prev)
    fields[6] = str(vol)
    fields[30] = ts_str
    fields[32] = str(pct)
    fields[37] = str(amount_wan)
    fields[38] = str(turnover)
    fields[39] = str(pe)
    fields[44] = "500.0"
    fields[45] = "600.0"
    fields[46] = str(pb)
    fields[49] = "1.2"
    fields[53] = str(pe_static)
    return f'v_{symbol}="{"~".join(fields)}";'


def test_circuit_breaker_exponential_backoff_and_fast_fail() -> None:
    clock = [100.0]
    breaker = CircuitBreaker(now=lambda: clock[0])

    assert breaker.is_open("host:a") is False
    delay1 = breaker.record_failure("host:a")
    assert delay1 == 60.0
    assert breaker.is_open("host:a") is True

    calls = 0

    def _opener(*_a, **_kw):
        nonlocal calls
        calls += 1
        return io.BytesIO(b"ok")

    with pytest.raises(ResilientHttpError, match="circuit open"):
        fetch_text_resilient(
            "https://example.test/data",
            circuit_key="host:a",
            circuit_breaker=breaker,
            opener=_opener,
            allow_curl_fallback=False,
        )
    assert calls == 0

    clock[0] += 61.0
    assert breaker.is_open("host:a") is False
    text = fetch_text_resilient(
        "https://example.test/data",
        circuit_key="host:a",
        circuit_breaker=breaker,
        opener=_opener,
        allow_curl_fallback=False,
    )
    assert text == "ok"
    assert calls == 1


def test_tencent_batch_valuation_enrichment_produces_scoring_safe_percentiles(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "tx_val.sqlite3")
    now = datetime(2026, 12, 9, 15, 0)
    repo.upsert_sources([
        SourceReference(source_id="src-ind", source_type="market", title="行业分类", published_at=now),
    ])

    codes = [f"6000{i:02d}.SH" for i in range(1, 13)]
    for code in codes:
        repo.save_industry_profile(IndustryProfile(
            ts_code=code,
            industry_name="半导体",
            industry_kind=IndustryKind.NON_FINANCIAL,
            source_id="src-ind",
            updated_at=now,
            source_verified=True,
        ))

    payload = "\n".join(
        _build_tencent_line(
            f"sh{code[:6]}",
            f"芯片{idx}",
            price=20.0 + idx,
            pe=10.0 + idx * 2.0,
            pb=1.5 + idx * 0.3,
        )
        for idx, code in enumerate(codes, start=1)
    )
    parsed = parse_tencent_batch_payload(payload, as_of=now)
    assert len(parsed) == 12
    assert parsed[0].ts_code == "600001.SH"
    assert parsed[0].pe_ttm == 12.0
    assert parsed[0].pb == 1.8
    assert parsed[0].amount == 123456.0 * 10_000.0

    provider = TencentValuationUniverseProvider(
        ts_codes=codes,
        max_workers=1,
        fetcher=lambda _url: payload,
    )
    result = TushareValuationEnrichmentService(repo, client=provider).enrich(
        "600003.SH", as_of=now, checked_at=now,
    )
    assert result.status.availability is FactAvailability.AVAILABLE
    assert result.snapshot is not None
    assert result.snapshot.valuation_method == "tencent_qt_exact_industry"
    assert result.snapshot.pe_peer_count == 11
    assert result.snapshot.industry_pe_percentile is not None

    # build_scorecard must accept tencent_qt_exact_industry v1 as AVAILABLE!
    card = build_scorecard(
        ts_code="600003.SH",
        as_of=now,
        industry_kind=IndustryKind.NON_FINANCIAL,
        bars=[DailyBar(ts_code="600003.SH", traded_at=now, open=20, high=21, low=19, close=20, volume=1000, source_id="src-ind")],
        valuation_snapshot=result.snapshot,
    )
    assert card.factor_statuses["valuation"] is FactorStatus.AVAILABLE
    assert card.factor_scores["valuation"] is not None


def test_eastmoney_datacenter_batch_financials_and_single_stock_f10() -> None:
    as_of = datetime(2026, 12, 9, 15, 0)

    def _fake_json_get(url: str, **_kwargs):
        if "RPT_LICO_FN_CPD" in url:
            if "2026-09-30" not in url:
                return {"result": {"pages": 0, "data": []}}
            return {
                "result": {
                    "pages": 1,
                    "data": [
                        {
                            "SECURITY_CODE": "600519",
                            "SECURITY_NAME_ABBR": "贵州茅台",
                            "REPORTDATE": "2026-09-30 00:00:00",
                            "NOTICE_DATE": "2026-10-31 00:00:00",
                            "YSTZ": 12.5,
                            "SJLTZ": 15.0,
                            "WEIGHTAVG_ROE": 24.4,
                            "MGJYXJJE": 67.2,
                            "XSMLL": 91.2,
                        }
                    ],
                }
            }
        if "RPT_DMSK_FN_BALANCE" in url:
            return {
                "result": {
                    "pages": 1,
                    "data": [
                        {
                            "SECURITY_CODE": "600519",
                            "REPORT_DATE": "2026-09-30 00:00:00",
                            "DEBT_ASSET_RATIO": 11.9,
                        }
                    ],
                }
            }
        if "RPT_F10_FINANCE_MAINFINADATA" in url:
            return {
                "result": {
                    "data": [
                        {
                            "SECUCODE": "600519.SH",
                            "REPORT_DATE": "2026-09-30 00:00:00",
                            "NOTICE_DATE": "2026-10-31 00:00:00",
                            "TOTALOPERATEREVETZ": 12.5,
                            "PARENTNETPROFITTZ": 15.0,
                            "ROEJQ": 24.4,
                            "ZCFZL": 11.9,
                            "MGJYXJJE": 67.2,
                            "XSMLL": 91.2,
                            "XSJLL": 50.9,
                        }
                    ]
                }
            }
        if "RPT_PUBLIC_OP_PREDICT" in url:
            return {
                "result": {
                    "pages": 1,
                    "data": [
                        {
                            "SECURITY_CODE": "600519",
                            "SECURITY_NAME_ABBR": "贵州茅台",
                            "REPORTDATE": "2026-12-31 00:00:00",
                            "NOTICE_DATE": "2026-12-08 00:00:00",
                            "FORECASTTYPE": "预增",
                            "FORECASTCONTENT": "预计2026年归属于上市公司股东的净利润同比增长20%",
                            "CHANGEREASONDSCRPT": "主营增长",
                        }
                    ],
                }
            }
        return {}

    batch = fetch_market_financials_batch(
        as_of=as_of,
        checked_at=as_of,
        known_codes={"600519.SH"},
        min_companies=1,
        json_get=_fake_json_get,
    )
    assert batch is not None
    assert "600519.SH" in batch.snapshots
    snap = batch.snapshots["600519.SH"]
    assert snap.revenue_yoy == 12.5
    assert snap.debt_to_asset == 11.9
    assert snap.missing_required_fields(as_of=as_of, policy=__import__("finscope.research", fromlist=["ScorePolicy"]).ScorePolicy()) == []

    f10 = EastmoneyDatacenterFinancialProvider(json_get=_fake_json_get).fetch_financial(
        "600519.SH", checked_at=as_of,
    )
    assert f10.availability is FactAvailability.AVAILABLE
    assert f10.snapshot is not None
    assert f10.snapshot.net_profit_margin == 50.9
    assert f10.source is not None

    fc = fetch_performance_forecasts_batch(now=as_of, known_codes={"600519.SH"}, json_get=_fake_json_get)
    assert fc is not None
    assert "600519.SH" in fc.events_by_code
    assert fc.events_by_code["600519.SH"][0].deterministic_impact == "positive"


def test_sina_money_flow_adapter_and_fallback_chain() -> None:
    checked_at = datetime(2026, 12, 9, 16, 0)

    def _fake_sina(url: str):
        if "ssl_qsfx_zjlrqs" in url:
            return [
                {"opendate": f"2026-12-0{d}", "netamount": str(1_000_000.0 * d), "r0_net": str(600_000.0 * d)}
                for d in range(9, 4, -1)
            ]
        if "ssi_ssfx_flzjtj" in url:
            return {"r0_in": "9000000", "r0_out": "3600000", "r1_in": "5000000", "r1_out": "2000000"}
        return []

    adapter = SinaMoneyFlowAdapter(json_get=_fake_sina)
    flow = collect_money_flow(
        "600519.SH",
        tushare=None,
        akshare=None,
        extra_providers=(adapter,),
        checked_at=checked_at,
        reference_as_of=datetime(2026, 12, 9, 0, 0),
    )
    assert flow.coverage == "可用"
    assert flow.provider == "Sina"
    assert flow.main_net_inflow == 9_000_000.0
    assert flow.main_net_inflow_5d == 35_000_000.0
    assert flow.large_order_net_inflow == 3_000_000.0
    assert flow.extra_large_order_net_inflow == 5_400_000.0
    assert flow.source is not None


def test_warmup_coordinator_rejects_cache_when_financials_or_valuations_missing(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "fresh_check.sqlite3")
    now = datetime(2026, 12, 9, 10, 0)
    bar_day = datetime(2026, 12, 8, 0, 0)
    repo.upsert_sources([SourceReference(source_id="src-bar", source_type="market", title="日线", published_at=bar_day)])

    secs = [Security(ts_code=f"60{i:04d}.SH", name=f"测试股{i}") for i in range(1, 211)]
    repo.upsert_securities_and_directory(secs)
    cards = [
        build_scorecard(
            ts_code=s.ts_code,
            as_of=bar_day,
            industry_kind=IndustryKind.NON_FINANCIAL,
            bars=[DailyBar(ts_code=s.ts_code, traded_at=bar_day, open=10, high=11, low=9, close=10, volume=100, source_id="src-bar")],
        )
        for s in secs
    ]
    repo.save_scorecards(cards)
    rebuild_screener_from_cache(repo, now=now)

    coordinator = WarmupCoordinator(
        repository_factory=lambda: repo,
        settings=Settings(database_path=tmp_path / "fresh_check.sqlite3"),
        now=lambda: now,
    )
    # Daily bars & scorecards exist, but financials & valuations are absent -> NOT fresh!
    fresh, total, scored, _latest = coordinator.is_cache_fresh(repo)
    assert total == 210
    assert scored == 210
    assert fresh is False

    # Add fresh financials (2026-09-30) and fresh valuations (2026-12-08) -> now fresh!
    repo.upsert_sources([
        SourceReference(source_id="src-fin", source_type="financial", title="三季报", published_at=bar_day),
        SourceReference(source_id="src-val", source_type="market", title="估值分位", published_at=bar_day),
    ])
    repo.save_financial_snapshots_batch({
        s.ts_code: FinancialSnapshot(
            report_period_end=datetime(2026, 9, 30),
            published_at=datetime(2026, 10, 31),
            source_id="src-fin",
            revenue_yoy=12.0,
            net_profit_yoy=15.0,
            roe=14.0,
            operating_cashflow=1.2,
            debt_to_asset=40.0,
            source_verified=True,
        )
        for s in secs
    })
    repo.save_valuation_snapshots_batch([
        ValuationSnapshot(
            ts_code=s.ts_code,
            as_of=bar_day,
            source_ids=("src-val",),
            pe_ttm=18.0,
            pb=2.5,
            industry_name="半导体",
            industry_pe_percentile=0.45,
            industry_pb_percentile=0.40,
            pe_peer_count=20,
            pb_peer_count=20,
            valuation_method="tencent_qt_exact_industry",
            valuation_method_version="v1",
            peer_evidence_source_id="src-val",
            source_verified=True,
        )
        for s in secs
    ])
    fresh2, _total2, _scored2, _latest2 = coordinator.is_cache_fresh(repo)
    assert fresh2 is True


def test_fast_market_sync_valuation_handles_loss_making_stock_without_validation_error(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "loss_val.sqlite3")
    now = datetime(2026, 12, 9, 15, 0)
    repo.upsert_sources([SourceReference(source_id="src-ind", source_type="financial", title="行业", published_at=now)])
    codes = [f"6001{i:02d}.SH" for i in range(1, 13)]
    for code in codes:
        repo.save_industry_profile(IndustryProfile(
            ts_code=code,
            industry_name="化工",
            industry_kind=IndustryKind.NON_FINANCIAL,
            source_id="src-ind",
            updated_at=now,
            source_verified=True,
        ))
    # First stock is loss-making (pe=-15 -> pe_ttm=None, pb=1.8 > 0); remaining 11 have positive PE and PB.
    lines = [
        _build_tencent_line(f"sh{codes[0][:6]}", "亏损股", price=10.0, pe=-15.0, pb=1.8),
        *[
            _build_tencent_line(f"sh{c[:6]}", f"化工{i}", price=12.0 + i, pe=10.0 + i, pb=1.2 + i * 0.2)
            for i, c in enumerate(codes[1:], start=1)
        ],
    ]
    tx_provider = TencentValuationUniverseProvider(ts_codes=codes, max_workers=1, fetcher=lambda _u: "\n".join(lines))
    svc = FastMarketSyncService(
        repo,
        Settings(database_path=tmp_path / "loss_val.sqlite3"),
        clients=MarketBatchClients(tencent_valuation_client=tx_provider),
        now=lambda: now,
    )
    used: list[str] = []
    saved = svc._sync_valuation_cross_section(now, now, used)
    assert saved == 12
    loss_snap = repo.get_valuation_snapshot(codes[0])
    assert loss_snap is not None
    assert loss_snap.pe_ttm is None
    assert loss_snap.pe_peer_count == 0
    assert loss_snap.pb_peer_count == 11
    assert loss_snap.industry_pb_percentile is not None
    assert loss_snap.valuation_method == "tencent_qt_exact_industry"

    # Regression: batch valuation source_type must be "financial" so
    # build_fundamental_research_evidence never raises research_context_invalid.
    from finscope.services.fundamental_research_facts import build_fundamental_research_evidence

    val_sources = repo.get_sources(list(loss_snap.source_ids))
    ind_profile = repo.get_industry_profile(codes[0])
    ind_sources = repo.get_sources([ind_profile.source_id]) if ind_profile else []
    ev = build_fundamental_research_evidence(
        ts_code=codes[0],
        financial=None,
        valuation=loss_snap,
        industry=ind_profile,
        statuses=(),
        sources=(*val_sources, *ind_sources),
        as_of=now,
    )
    assert ev.snapshot.coverage.valuation.state == "部分可用"
    assert any(s.source_id == loss_snap.peer_evidence_source_id for s in ev.sources)


