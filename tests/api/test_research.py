"""Read-only archive and notification API contracts."""

from __future__ import annotations

from datetime import datetime

from finscope.data.models import DailyBar, Security
from finscope.models import AgentAssessment, ClaimEvidence, ExecutiveBrief, ResearchBrief, SourceReference
from finscope.research import AttentionRating, IndustryKind, ResearchScorecard, ResearchStyle
from finscope.services.scorecard_research import build_scorecard_research_context
from finscope.services.technical_research_facts import MoneyFlowCollection, build_technical_research_evidence


NOW = datetime(2026, 7, 25, 18, 0)


def _archive(repository, *, source_url: str | None = None, technical_evidence=None, executive=None) -> str:
    source = SourceReference(
        source_id="market-1", source_type="market", title="冻结行情", published_at=NOW, url=source_url,
    )
    repository.upsert_sources([source])
    card = ResearchScorecard(
        ts_code="600519.SH", as_of=NOW, style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.UNKNOWN, score=50, rating=AttentionRating.WATCH,
        coverage_rate=0.2, factor_scores={"fundamental": None, "valuation": None, "technical": 50, "event": None},
        hard_risk_triggered=False, data_gaps=("行业未覆盖",), risk_not_covered=("质押",),
        source_ids=("market-1",), policy_version="attention-v2", deep_research_eligible=False,
    )
    context = build_scorecard_research_context(
        repository, card, "贵州茅台", technical_evidence=technical_evidence,
    )
    brief = ResearchBrief(
        executive_brief=executive,
        brief_id="brief-api", event=context.event, final_summary="冻结结论", risk_level="medium",
        evidence_completeness=1, action="review", assessments=[
            AgentAssessment(
                agent_name="technical_analyst", stance="neutral", summary="行情缓存",
                claims=["行情缓存"], claim_evidence=[ClaimEvidence(
                    claim_id="technical-1", claim="行情缓存", evidence_ids=["market-1"],
                )], evidence_ids=["market-1"], confidence=0.6,
            ),
            AgentAssessment(
                agent_name="bull_researcher", stance="support", summary="Bull 结论",
                claims=["Bull 结论"], claim_evidence=[ClaimEvidence(
                    claim_id="bull-1", claim="Bull 结论", evidence_ids=["market-1"],
                    upstream_claim_ids=["technical-1"],
                )], evidence_ids=["market-1"], confidence=0.6,
            ),
            AgentAssessment(
                agent_name="bear_researcher", stance="risk", summary="Bear 结论",
                claims=["Bear 结论"], claim_evidence=[ClaimEvidence(
                    claim_id="bear-1", claim="Bear 结论", evidence_ids=["market-1"],
                    upstream_claim_ids=["bull-1", "technical-1"],
                )], evidence_ids=["market-1"], confidence=0.6,
            ),
        ], generated_at=NOW,
    )
    return repository.save_scorecard_research_run(
        brief, context=context, model_name="test-model", prompt_version="test-prompt",
    )


def test_research_history_and_notifications_are_local_read_only(api_client, api_repository) -> None:
    run_id = _archive(api_repository)
    api_repository.add_notification(ts_code="600519.SH", category="candidate", title="候选", body="本地提醒")

    history = api_client.get("/api/v1/research-runs")
    detail = api_client.get(f"/api/v1/research-runs/{run_id}")
    notifications = api_client.get("/api/v1/notifications")
    scan = api_client.get("/api/v1/operations/scans/latest")

    assert history.status_code == detail.status_code == notifications.status_code == scan.status_code == 200
    assert history.json()["data"]["items"][0]["run_id"] == run_id
    assert history.json()["data"]["items"][0]["name"] == "贵州茅台"
    assert detail.json()["data"]["brief"]["executive_brief"] is None
    assert detail.json()["data"]["name"] == "贵州茅台"
    assert detail.json()["data"]["snapshot_state"] == "valid"
    assert detail.json()["data"]["snapshot"]["scorecard"]["score"] == 50.0
    assert detail.json()["data"]["prompt_version"] == "test-prompt"
    assessments = detail.json()["data"]["brief"]["assessments"]
    assert assessments[0]["claim_evidence"] == [{
        "claim_id": "technical-1",
        "claim": "行情缓存",
        "evidence_ids": ["market-1"],
        "upstream_claim_ids": [],
    }]
    assert assessments[1]["claim_evidence"][0] == {
        "claim_id": "bull-1", "claim": "Bull 结论", "evidence_ids": ["market-1"],
        "upstream_claim_ids": ["technical-1"],
    }
    assert assessments[2]["claim_evidence"][0] == {
        "claim_id": "bear-1", "claim": "Bear 结论", "evidence_ids": ["market-1"],
        "upstream_claim_ids": ["bull-1", "technical-1"],
    }
    assert "raw_prompt" not in detail.text
    assert notifications.json()["data"]["items"][0]["title"] == "候选"
    assert scan.json()["data"] == {"latest_scheduled_scan": None}


def test_research_detail_api_keeps_frozen_technical_daily_and_moneyflow_sources(api_client, api_repository) -> None:
    """History API returns generation-time technical evidence without provider reads."""

    daily_source = SourceReference(
        source_id="daily-600519-20260725", source_type="market", title="生成时日线",
        published_at=NOW, excerpt="生成时OHLCV",
    )
    money_flow = MoneyFlowCollection.available(
        ts_code="600519.SH", provider="Tushare", endpoint="moneyflow", as_of=NOW,
        checked_at=NOW, unit="元", main_net_inflow=123.0,
        field_semantics="净流入金额（买入额减卖出额）",
    )
    evidence = build_technical_research_evidence(
        "600519.SH", [DailyBar(
            ts_code="600519.SH", traded_at=NOW, open=1500, high=1510, low=1490,
            close=1505, volume=1000, source_id=daily_source.source_id,
        )], daily_sources=(daily_source,), money_flow=money_flow,
    )
    run_id = _archive(api_repository, technical_evidence=evidence)

    # A current mutable source must not influence the already saved API response.
    api_repository.upsert_sources([
        daily_source.model_copy(update={"excerpt": "今日数据，不能回填历史"}),
        money_flow.source.model_copy(update={"excerpt": "今日资金流，不能回填历史"}),
    ])
    response = api_client.get(f"/api/v1/research-runs/{run_id}")

    assert response.status_code == 200
    sources = response.json()["data"]["snapshot"]["sources"]
    assert sources[daily_source.source_id]["excerpt"] == "生成时OHLCV"
    assert sources[money_flow.source.source_id]["excerpt"].startswith("Provider=Tushare")
    assert evidence.technical_source.source_id in sources
    assert "raw_prompt" not in response.text


def test_deleting_one_research_archive_preserves_other_archives_and_market_cache(api_client, api_repository) -> None:
    first_run_id = _archive(api_repository)
    second_run_id = _archive(api_repository)
    api_repository.upsert_securities([Security(ts_code="600519.SH", name="贵州茅台")])
    api_repository.upsert_daily_bars([DailyBar(
        ts_code="600519.SH", traded_at=NOW, open=1500, high=1510, low=1490,
        close=1505, volume=1000, source_id="market-1",
    )])

    response = api_client.delete(f"/api/v1/research-runs/{first_run_id}")

    assert response.status_code == 200
    assert response.json()["data"] == {"run_id": first_run_id, "deleted": True}
    assert api_client.get(f"/api/v1/research-runs/{first_run_id}").status_code == 404
    assert api_client.get(f"/api/v1/research-runs/{second_run_id}").status_code == 200
    assert len(api_repository.get_daily_bars("600519.SH")) == 1


def test_deleting_unknown_research_archive_returns_not_found(api_client) -> None:
    assert api_client.delete("/api/v1/research-runs/missing-run").status_code == 404


def test_archive_returns_frozen_executive_brief(api_client, api_repository) -> None:
    executive = ExecutiveBrief(
        headline="回款承压", verdict_tag="经营分化", core_thesis="应收增速高于营收。",
        key_drivers=["营收增长"], key_risks=["应收增加"], watch_checklist=["经营现金流"],
        scenarios=[{"label": "回款改善", "condition": "账期缩短", "implication": "现金增加", "watch_metric": "账期"}],
        coverage_note="估值未覆盖",
    )
    run_id = _archive(api_repository, executive=executive)
    response = api_client.get(f"/api/v1/research-runs/{run_id}")
    assert response.status_code == 200
    assert response.json()["data"]["brief"]["executive_brief"] == executive.model_dump(mode="json")
