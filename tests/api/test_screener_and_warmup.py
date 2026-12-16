"""TDD tests for full-market screener, hot stocks, warmup status, and async briefs."""

from __future__ import annotations

import builtins
from datetime import datetime
import time
from types import SimpleNamespace

from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.research import IndustryKind, build_scorecard
from finscope.services.actions import ActionOutcome, ActionService
from finscope.services.fast_market_sync import WarmupStatus
from finscope.storage import HotStockItem, ScreenerSnapshotRow
from finscope.watchlist import WatchlistEntry


def _seed_screener_data(api_repository) -> None:
    now = datetime(2026, 12, 8, 15, 0)
    api_repository.upsert_securities_and_directory([
        Security(ts_code="600519.SH", name="贵州茅台"),
        Security(ts_code="300750.SZ", name="宁德时代"),
        Security(ts_code="002759.SZ", name="ST天际"),
    ])
    api_repository.upsert_watchlist_entry(WatchlistEntry(ts_code="600519.SH", name="贵州茅台", enabled=True))
    api_repository.bulk_upsert_screener_snapshots([
        ScreenerSnapshotRow(
            ts_code="600519.SH", name="贵州茅台", industry_name="白酒",
            latest_price=1520.0, change_percent=2.3, turnover_rate=0.5, volume=10000.0, amount=1.5e9,
            pe_ttm=22.0, pb=7.5, hot_rank=2, is_csi300=True, in_watchlist=True,
            score=84.5, rating="强烈关注", coverage_rate=1.0, hard_risk_triggered=False,
            risk_penalty=0.0, risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
            risk_qualified_wording="未发现已验证熔断项，不代表全部风险已核查。",
            reason="评分卡数据完整", data_gaps=(), as_of=now, updated_at=now,
        ),
        ScreenerSnapshotRow(
            ts_code="300750.SZ", name="宁德时代", industry_name="电池",
            latest_price=245.0, change_percent=4.8, turnover_rate=1.8, volume=50000.0, amount=5.2e9,
            pe_ttm=20.0, pb=4.1, hot_rank=1, is_csi300=True, in_watchlist=False,
            score=71.0, rating="适度关注", coverage_rate=0.8, hard_risk_triggered=False,
            risk_penalty=0.0, risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
            risk_qualified_wording="未发现已验证熔断项，不代表全部风险已核查。",
            reason="评分卡数据完整", data_gaps=(), as_of=now, updated_at=now,
        ),
        ScreenerSnapshotRow(
            ts_code="002759.SZ", name="ST天际", industry_name="化工",
            latest_price=8.2, change_percent=-5.0, turnover_rate=3.2, volume=20000.0, amount=1.6e8,
            pe_ttm=None, pb=1.2, hot_rank=None, is_csi300=False, in_watchlist=False,
            score=22.0, rating="谨慎规避", coverage_rate=0.75, hard_risk_triggered=True,
            risk_penalty=10.0, risk_label="已触发硬风险熔断", risk_tone="risk",
            risk_qualified_wording="已保存评分卡记录了硬风险熔断。",
            reason="已触发硬风险熔断", data_gaps=(), as_of=now, updated_at=now,
        ),
    ])
    api_repository.replace_hot_stocks(
        "popularity",
        [
            HotStockItem(
                category="popularity", rank=1, ts_code="300750.SZ", name="宁德时代",
                industry_name="电池", latest_price=245.0, change_percent=4.8, amount=5.2e9,
                score=71.0, rating="适度关注", hard_risk_triggered=False,
                risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
                source_id="src-hot", as_of=now, updated_at=now,
            ),
        ],
    )


def test_screener_hot_and_warmup_get_routes_are_fast_and_read_only(api_client, api_repository, monkeypatch) -> None:
    _seed_screener_data(api_repository)

    forbidden = ("finscope.data.tushare", "finscope.data.akshare", "finscope.agents", "finscope.graph.live")
    original_import = builtins.__import__

    def guarded(name, globals=None, locals=None, fromlist=(), level=0):
        if name.startswith(forbidden):
            raise AssertionError(f"read-only GET must not import {name}")
        return original_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", guarded)

    screener = api_client.get("/api/v1/stocks/screener?scope=all&exclude_hard_risk=true&sort=score_desc&page=1&page_size=20")
    assert screener.status_code == 200
    data = screener.json()["data"]
    assert data["total"] == 2
    assert [item["ts_code"] for item in data["items"]] == ["600519.SH", "300750.SZ"]
    assert data["summary"]["total_count"] == 3
    assert data["summary"]["hard_risk_count"] == 1

    hot = api_client.get("/api/v1/stocks/hot")
    assert hot.status_code == 200
    assert hot.json()["data"]["items"]["popularity"][0]["ts_code"] == "300750.SZ"

    warmup = api_client.get("/api/v1/operations/warmup-status")
    assert warmup.status_code == 200
    assert warmup.json()["data"]["state"] in {"idle", "ready", "syncing", "offline_cached", "failed"}

    jobs = api_client.get("/api/v1/research-runs/jobs")
    assert jobs.status_code == 200
    assert jobs.json()["data"]["items"] == []


def test_screener_falls_back_to_legacy_scorecards_when_snapshot_table_is_empty(api_client, api_repository) -> None:
    now = datetime(2026, 12, 8, 15, 0)
    api_repository.upsert_securities([Security(ts_code="002156.SZ", name="通富微电")])
    api_repository.upsert_watchlist_entry(WatchlistEntry(ts_code="002156.SZ", name="通富微电", enabled=True))
    api_repository.upsert_sources([
        SourceReference(source_id="src-bar", source_type="market", title="日线", published_at=now),
    ])
    bars = [
        DailyBar(ts_code="002156.SZ", traded_at=now, open=20, high=21, low=19, close=20.5, volume=1000, source_id="src-bar")
    ]
    api_repository.upsert_daily_bars(bars)
    card = build_scorecard(
        ts_code="002156.SZ", as_of=now, industry_kind=IndustryKind.NON_FINANCIAL, bars=bars,
    )
    api_repository.save_scorecards([card])

    resp = api_client.get("/api/v1/stocks/screener?scope=all")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["total"] == 1
    assert data["items"][0]["ts_code"] == "002156.SZ"
    assert data["items"][0]["in_watchlist"] is True


def test_non_watchlist_stock_can_open_workbench_and_trigger_async_research(api_client, api_repository) -> None:
    _seed_screener_data(api_repository)

    # 300750.SZ is NOT in watchlist, yet workbench must open cleanly
    wb = api_client.get("/api/v1/stocks/300750.SZ/workbench")
    assert wb.status_code == 200
    assert wb.json()["data"]["identity"] == {"ts_code": "300750.SZ", "name": "宁德时代", "enabled": False}

    # Explicit async research generation returns immediately with queued job_id
    class _FastFakeActions:
        def generate_research(self, ts_code: str, *, enrich_if_needed: bool = False) -> ActionOutcome:
            return ActionOutcome(
                "research", "succeeded",
                details={"run_id": f"run-{ts_code}", "notification_id": f"notice-{ts_code}"},
            )

    api_client.app.state.action_service = _FastFakeActions()
    post_resp = api_client.post("/api/v1/stocks/300750.SZ/research-runs?async_mode=true")
    assert post_resp.status_code == 200
    outcome = post_resp.json()["data"]
    assert outcome["status"] == "queued"
    job_id = outcome["details"]["job_id"]
    assert job_id

    # Poll until background job finishes
    final_job = None
    for _ in range(40):
        poll = api_client.get(f"/api/v1/research-runs/jobs/{job_id}")
        assert poll.status_code == 200
        final_job = poll.json()["data"]
        if final_job["status"] in {"succeeded", "failed"}:
            break
        time.sleep(0.05)
    assert final_job is not None
    assert final_job["status"] == "succeeded"
    assert final_job["run_id"] == "run-300750.SZ"


def test_async_research_job_failure_persists_specific_notification(api_client, api_repository) -> None:
    _seed_screener_data(api_repository)

    class _BalanceFailingActions:
        def generate_research(self, ts_code: str, *, enrich_if_needed: bool = False) -> ActionOutcome:
            return ActionOutcome("research", "failed", "llm_insufficient_balance")

    api_client.app.state.action_service = _BalanceFailingActions()
    post_resp = api_client.post("/api/v1/stocks/300750.SZ/research-runs?async_mode=true")
    assert post_resp.status_code == 200
    job_id = post_resp.json()["data"]["details"]["job_id"]

    final_job = None
    for _ in range(40):
        poll = api_client.get(f"/api/v1/research-runs/jobs/{job_id}")
        assert poll.status_code == 200
        final_job = poll.json()["data"]
        if final_job["status"] in {"succeeded", "failed"}:
            break
        time.sleep(0.05)

    assert final_job is not None
    assert final_job["status"] == "failed"
    assert final_job["error_code"] == "llm_insufficient_balance"
    assert final_job["notification_id"]

    notices = api_client.get("/api/v1/notifications").json()["data"]["items"]
    matched = [item for item in notices if item["notification_id"] == final_job["notification_id"]]
    assert len(matched) == 1
    assert matched[0]["title"] == "简报未完成 · 模型账号余额不足"
    assert "宁德时代（300750.SZ）" in matched[0]["body"]
    assert "余额不足" in matched[0]["body"]


def test_explicit_warmup_post_dispatches_coordinator(api_client) -> None:
    class _FakeCoordinator:
        def __init__(self) -> None:
            self.triggered = 0

        def status(self) -> WarmupStatus:
            return WarmupStatus(state="ready", stage="ready", stage_label="已就绪", progress_percent=100)

        def trigger_async(self, *, force: bool = False) -> WarmupStatus:
            self.triggered += 1
            return WarmupStatus(state="syncing", stage="directory_and_spot", stage_label="同步中", progress_percent=10)

    coord = _FakeCoordinator()
    api_client.app.state.warmup_coordinator = coord
    resp = api_client.post("/api/v1/operations/warmup")
    assert resp.status_code == 200
    assert resp.json()["data"]["status"] == "queued"
    assert coord.triggered == 1


def test_screener_api_accepts_style_parameter_and_returns_sub_scores(api_client, api_repository) -> None:
    now = datetime(2026, 12, 9, 15, 0)
    api_repository.bulk_upsert_screener_snapshots([
        ScreenerSnapshotRow(
            ts_code="002268.SZ", name="卫士通", industry_name="软件",
            latest_price=22.5, change_percent=9.9, turnover_rate=8.0, volume=100000.0, amount=2e9,
            pe_ttm=80.0, pb=6.0, hot_rank=1, is_csi300=False, in_watchlist=False,
            score=58.0, rating="看多", coverage_rate=1.0, hard_risk_triggered=False,
            risk_penalty=0.0, risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
            risk_qualified_wording="未发现已验证熔断项。",
            reason="技术强", data_gaps=(), as_of=now, updated_at=now,
            technical_score=90.0, fundamental_score=30.0, valuation_score=20.0,
            event_delta=0.0, technical_rating="强烈看多",
        ),
        ScreenerSnapshotRow(
            ts_code="600519.SH", name="贵州茅台", industry_name="白酒",
            latest_price=1500.0, change_percent=-1.2, turnover_rate=0.4, volume=20000.0, amount=3e9,
            pe_ttm=16.0, pb=5.0, hot_rank=5, is_csi300=True, in_watchlist=True,
            score=55.6, rating="看多", coverage_rate=1.0, hard_risk_triggered=False,
            risk_penalty=0.0, risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
            risk_qualified_wording="未发现已验证熔断项。",
            reason="基本面强", data_gaps=(), as_of=now, updated_at=now,
            technical_score=20.0, fundamental_score=92.0, valuation_score=90.0,
            event_delta=0.0, technical_rating="强烈看空",
        ),
    ])

    resp_mom = api_client.get("/api/v1/stocks/screener?style=momentum&sort=score_desc")
    assert resp_mom.status_code == 200
    mom_data = resp_mom.json()["data"]
    assert mom_data["style"] == "momentum"
    assert [i["ts_code"] for i in mom_data["items"]] == ["002268.SZ", "600519.SH"]
    assert mom_data["items"][0]["technical_rating"] == "强烈看多"
    assert mom_data["items"][0]["technical_score"] == 90.0

    resp_val = api_client.get("/api/v1/stocks/screener?style=value&sort=score_desc")
    assert resp_val.status_code == 200
    val_data = resp_val.json()["data"]
    assert val_data["style"] == "value"
    assert [i["ts_code"] for i in val_data["items"]] == ["600519.SH", "002268.SZ"]

