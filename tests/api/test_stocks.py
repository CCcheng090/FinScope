"""Read-only contracts for stock lookup and workbench resources."""

from __future__ import annotations

from datetime import datetime, timedelta

from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.research import AttentionRating, FactAvailability, FactDomain, IndustryKind, ResearchScorecard, ResearchStyle, SourceStatus
from finscope.research import HardRiskCheck, RiskCheckStatus, RiskSnapshot
from finscope.watchlist import WatchlistEntry


AS_OF = datetime(2026, 7, 25, 18, 0)
CODE = "600519.SH"


def _seed_stock(repository) -> None:
    repository.upsert_securities([Security(ts_code=CODE, name="贵州茅台")])
    repository.upsert_security_directory([
        Security(ts_code=CODE, name="贵州茅台"), Security(ts_code="000001.SZ", name="平安银行"),
    ])
    repository.upsert_watchlist_entry(WatchlistEntry(ts_code=CODE, name="贵州茅台"))
    repository.upsert_sources([SourceReference(
        source_id="market-cache", source_type="market", title="本地日线缓存", published_at=AS_OF,
        excerpt="已保存的真实日线来源",
    )])
    repository.upsert_daily_bars([
        DailyBar(
            ts_code=CODE, traded_at=AS_OF - timedelta(days=4 - item), open=100 + item,
            high=101 + item, low=99 + item, close=100 + item, volume=1000 + item,
            source_id="market-cache",
        ) for item in range(5)
    ])
    repository.save_scorecards([ResearchScorecard(
        ts_code=CODE, as_of=AS_OF, style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.UNKNOWN, score=50, rating=AttentionRating.WATCH,
        coverage_rate=0.2, factor_scores={"fundamental": None, "valuation": None, "technical": 50, "event": None},
        hard_risk_triggered=False, data_gaps=("行业未覆盖",), risk_not_covered=("质押",),
        source_ids=("market-cache",), policy_version="attention-v2", deep_research_eligible=False,
    )])


def test_stock_search_matches_code_or_name_from_local_lists(api_client, api_repository) -> None:
    _seed_stock(api_repository)

    by_code = api_client.get("/api/v1/stocks", params={"query": "600519"})
    by_name = api_client.get("/api/v1/stocks", params={"query": "平安"})

    assert by_code.status_code == by_name.status_code == 200
    assert by_code.json()["data"]["items"] == [{"ts_code": CODE, "name": "贵州茅台", "enabled": True}]
    assert by_name.json()["data"]["items"] == [{"ts_code": "000001.SZ", "name": "平安银行", "enabled": False}]


def test_post_watchlist_adds_a_stock_then_schedules_only_soft_risk_initialization(
    api_client, api_repository, monkeypatch,
) -> None:
    import finscope.api.routers.stocks as stocks_router

    _seed_stock(api_repository)
    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(
        stocks_router,
        "initialize_soft_risk_cache",
        lambda _repository, _settings, ts_code, name: calls.append((ts_code, name)),
    )

    response = api_client.post(
        "/api/v1/stocks/watchlist",
        json={"ts_code": "000001.sz", "name": "平安银行"},
    )

    assert response.status_code == 200
    assert response.json()["data"] == {
        "ts_code": "000001.SZ", "name": "平安银行", "enabled": True,
    }
    assert api_repository.get_watchlist_entry("000001.SZ").enabled is True
    assert calls == [("000001.SZ", "平安银行")]


def test_delete_watchlist_disables_only_the_pool_entry_and_preserves_cached_history(api_client, api_repository) -> None:
    _seed_stock(api_repository)
    before_bars = api_repository.count_daily_bars()

    response = api_client.delete(f"/api/v1/stocks/{CODE}/watchlist")

    assert response.status_code == 200
    assert response.json()["data"] == {"ts_code": CODE, "name": "贵州茅台", "enabled": False}
    assert api_repository.get_watchlist_entry(CODE).enabled is False
    assert api_repository.count_daily_bars() == before_bars


def test_workbench_reads_cached_bars_and_qualified_risk_state_without_sync(api_client, api_repository) -> None:
    _seed_stock(api_repository)
    before = api_repository.count_daily_bars()

    response = api_client.get(f"/api/v1/stocks/{CODE}/workbench")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["identity"] == {"ts_code": CODE, "name": "贵州茅台", "enabled": True}
    assert data["market"]["bars"][-1]["close"] == 104.0
    assert data["market"]["bars"][-1]["ma5"] == 102.0
    assert data["market"]["bars"][-1]["ma20"] is None
    assert data["risk"]["state"] == "未覆盖"
    assert data["risk"]["qualified_status"] is None
    assert data["scorecard"]["state"] == "available"
    assert data["scorecard"]["data"]["rating"] == "观望"
    assert data["financial"] == {"state": "数据缺失", "data": None}
    assert data["sources"] == {"state": "available", "items": [{
        "source_id": "market-cache", "source_type": "market", "title": "本地日线缓存",
        "published_at": "2026-07-25T18:00:00", "excerpt": "已保存的真实日线来源", "url": None,
    }]}
    assert api_repository.count_daily_bars() == before


def test_daily_bar_route_returns_a_read_only_range_from_sqlite_cache(api_client, api_repository) -> None:
    _seed_stock(api_repository)
    before = api_repository.count_daily_bars()

    response = api_client.get(f"/api/v1/stocks/{CODE}/daily-bars", params={"range": "1m"})

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["ts_code"] == CODE
    assert data["requested_range"] == "1m"
    assert data["state"] == "available"
    assert data["available_from"] == "2026-07-21T18:00:00"
    assert data["available_to"] == "2026-07-25T18:00:00"
    assert [item["close"] for item in data["bars"]] == [100.0, 101.0, 102.0, 103.0, 104.0]
    assert data["bars"][-1]["ma5"] == 102.0
    assert api_repository.count_daily_bars() == before


def test_workbench_explicitly_marks_absent_score_risk_event_and_source_domains(api_client, api_repository) -> None:
    api_repository.upsert_securities([Security(ts_code=CODE, name="贵州茅台")])

    response = api_client.get(f"/api/v1/stocks/{CODE}/workbench")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["scorecard"] == {
        "state": "数据缺失", "data": None, "gaps": ["尚无持久化评分卡"],
    }
    risk = data["risk"]
    assert {key: value for key, value in risk.items() if key != "radar"} == {
        "state": "未覆盖", "qualified_status": None,
        "snapshot": {"state": "数据缺失", "data": None},
        "verified_penalties": {"state": "未覆盖", "items": []},
        "soft_risk_coverage": {"state": "未覆盖", "items": [
            {"key": "pledge", "name": "股权质押", "state": "未覆盖", "source_ids": []},
            {"key": "shareholder_change", "name": "股东变动", "state": "未覆盖", "source_ids": []},
            {"key": "unlock", "name": "限售解禁", "state": "未覆盖", "source_ids": []},
        ]},
        "gaps": ["缺少已保存的硬风险核查快照", "软风险项目尚未覆盖，当前未纳入质押、股东变动和限售解禁信息。"],
    }
    assert risk["radar"]["state"] == "not_covered"
    assert [item["key"] for item in risk["radar"]["items"]] == [
        "hard_risk", "earnings", "financial", "market", "announcement",
    ]
    assert data["verified_events"] == {"state": "未覆盖", "items": []}
    assert data["source_statuses"] == {"state": "未覆盖", "items": []}
    assert data["sources"] == {"state": "未覆盖", "items": []}


def test_workbench_only_qualifies_no_hard_risk_after_persisted_verified_check(api_client, api_repository) -> None:
    _seed_stock(api_repository)
    api_repository.upsert_sources([SourceReference(
        source_id="risk-check", source_type="announcement", title="风险核查来源", published_at=AS_OF,
    )])
    api_repository.save_risk_snapshot(RiskSnapshot(
        ts_code=CODE, as_of=AS_OF, checks=(HardRiskCheck(
            risk_type="st_delisting", status=RiskCheckStatus.VERIFIED_ABSENT, as_of=AS_OF,
            source_ids=("risk-check",), summary="已核验 ST/退市标识。",
        ),),
    ))

    response = api_client.get(f"/api/v1/stocks/{CODE}/workbench")

    assert response.status_code == 200
    assert response.json()["data"]["risk"]["state"] == "已核查"
    assert response.json()["data"]["risk"]["qualified_status"] == "未发现已验证熔断项，不代表全部风险已核查。"


def test_workbench_redacts_source_url_and_unrecognized_source_error_code(api_client, api_repository) -> None:
    api_repository.upsert_securities([Security(ts_code=CODE, name="贵州茅台")])
    api_repository.upsert_sources([SourceReference(
        source_id="source-private-url", source_type="market", title="可审计行情来源", published_at=AS_OF,
        url="https://source.example/evidence?api_key=super-secret-token&symbol=600519",
        excerpt="缓存来源摘要",
    )])
    api_repository.upsert_daily_bars([DailyBar(
        ts_code=CODE, traded_at=AS_OF, open=100, high=101, low=99, close=100, volume=1000,
        source_id="source-private-url",
    )])
    api_repository.save_source_status(SourceStatus(
        ts_code=CODE, domain=FactDomain.FINANCIAL, provider="fixture", endpoint="fina_indicator",
        availability=FactAvailability.UNAVAILABLE, checked_at=AS_OF, error_code="token=super-secret-token",
    ))

    response = api_client.get(f"/api/v1/stocks/{CODE}/workbench")

    assert response.status_code == 200
    payload = response.json()["data"]
    assert payload["sources"]["items"] == [{
        "source_id": "source-private-url", "source_type": "market", "title": "可审计行情来源",
        "published_at": "2026-07-25T18:00:00", "excerpt": "缓存来源摘要", "url": "https://source.example/evidence",
    }]
    assert payload["source_statuses"]["items"][0]["error_code"] == "unknown_error"
    assert "super-secret-token" not in response.text
    assert "api_key" not in response.text


def test_workbench_unknown_stock_uses_safe_not_found_envelope(api_client) -> None:
    response = api_client.get("/api/v1/stocks/999999.SZ/workbench")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_workbench_exposes_compact_tv_votes_in_scorecard_factor_details(api_client, api_repository) -> None:
    from datetime import timedelta
    from finscope.research import build_scorecard

    api_repository.upsert_securities([Security(ts_code=CODE, name="贵州茅台")])
    api_repository.upsert_sources([
        SourceReference(source_id=f"bar-{i}", source_type="market", title="日线", published_at=AS_OF)
        for i in range(60)
    ])
    bars = [
        DailyBar(
            ts_code=CODE,
            traded_at=AS_OF - timedelta(days=59 - i),
            open=100 + i * 0.5,
            high=102 + i * 0.5,
            low=99 + i * 0.5,
            close=101 + i * 0.5,
            volume=10_000 + i * 100,
            source_id=f"bar-{i}",
        )
        for i in range(60)
    ]
    api_repository.upsert_daily_bars(bars)
    card = build_scorecard(ts_code=CODE, as_of=AS_OF, industry_kind=IndustryKind.NON_FINANCIAL, bars=bars)
    api_repository.save_scorecards([card])

    response = api_client.get(f"/api/v1/stocks/{CODE}/workbench")
    assert response.status_code == 200
    sc = response.json()["data"]["scorecard"]["data"]
    tech = sc["factor_details"]["technical"]
    assert "source_ids" not in tech
    assert tech["ma_total"] > 0
    assert tech["osc_total"] > 0
    assert tech["tv_total"] == tech["ma_total"] + tech["osc_total"]
    assert tech["tv_rating"] in {"强烈看多", "看多", "中立", "看空", "强烈看空"}

    profile = response.json()["data"]["trading_profile"]
    assert profile["bar_count"] == 60
    assert profile["zone_120d"] is not None
    assert profile["avg_amount_20d_yuan"] is not None
    assert profile["ann_vol_pct"] is not None
    assert profile["max_drawdown_pct"] is not None
    assert profile["next_limit_up"] is not None
    assert profile["next_limit_down"] is not None
    assert profile["limit_ratio"] == 0.1
    assert response.json()["data"]["recent_briefs"] == []


def test_workbench_includes_stock_recent_briefs_read_only(api_client, api_repository) -> None:
    from finscope.models import AgentAssessment, DebateIssueVerdict, DebateVerdict, ResearchBrief, RiskLevel, StockEvent

    api_repository.upsert_securities([
        Security(ts_code=CODE, name="贵州茅台"),
        Security(ts_code="000858.SZ", name="五粮液"),
    ])
    event_a = StockEvent(
        event_id="evt-a", ts_code=CODE, name="贵州茅台",
        event_type="scorecard_research", occurred_at=AS_OF, detected_at=AS_OF,
        trigger_reason="测试", trigger_value=72.0, source_ids=["src-a"],
    )
    assessment = AgentAssessment(
        agent_name="research_manager", stance="neutral",
        summary="汇总结论", claims=["核心结论"], evidence_ids=["src-a"],
        uncertainties=[], confidence=0.7,
    )
    brief_a = ResearchBrief(
        brief_id="brief-mt-1",
        event=event_a,
        risk_level=RiskLevel.MEDIUM,
        evidence_completeness=0.85,
        assessments=[assessment],
        final_summary="贵州茅台多空辩论后偏向多头观察。",
        action="review",
        generated_at=AS_OF,
        debate_verdict=DebateVerdict(
            rounds_completed=2,
            stopped_reason="max_rounds",
            issues=[
                DebateIssueVerdict(
                    topic="盈利韧性与估值匹配度",
                    evidence_assessment="多头证据更充分",
                    verdict="bull_stronger",
                    resolution_condition="关注下季报营收增速是否低于预期",
                ),
            ],
        ),
    )
    event_b = StockEvent(
        event_id="evt-b", ts_code="000858.SZ", name="五粮液",
        event_type="scorecard_research", occurred_at=AS_OF, detected_at=AS_OF,
        trigger_reason="测试", trigger_value=60.0, source_ids=["src-b"],
    )
    brief_b = ResearchBrief(
        brief_id="brief-wly-1",
        event=event_b,
        risk_level=RiskLevel.LOW,
        evidence_completeness=0.9,
        assessments=[assessment],
        final_summary="五粮液结论不应出现在茅台工作台。",
        action="review",
        generated_at=AS_OF,
    )
    run_mt = api_repository.save_research_run(
        brief_a,
        model_name="deepseek-flash",
        prompt_version="debate-v3-r2@institutional_balanced@1.1.0",
    )
    api_repository.save_research_run(
        brief_b,
        model_name="deepseek-flash",
        prompt_version="debate-v3-r2@institutional_balanced@1.1.0",
    )

    response = api_client.get(f"/api/v1/stocks/{CODE}/workbench")
    assert response.status_code == 200
    recent = response.json()["data"]["recent_briefs"]
    assert len(recent) == 1
    assert recent[0]["run_id"] == run_mt
    assert recent[0]["verdict_winner"] == "insufficient_evidence"
    assert recent[0]["debate_complete"] is False
    assert recent[0]["risk_level"] == "medium"
    assert recent[0]["final_summary"] == "历史记录无法确认双边完整性，未完成双边辩论，本次不作多空比较。"
    assert recent[0]["final_summary"] == recent[0]["debate_integrity_note"]

