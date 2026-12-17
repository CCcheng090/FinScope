"""TDD tests for materialized screener snapshot, hot stocks, and async research jobs."""

from __future__ import annotations

import sqlite3
from datetime import datetime

from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.storage import (
    HotStockItem,
    ResearchJob,
    ScreenerSnapshotRow,
    SQLiteRepository,
)
from finscope.watchlist import WatchlistEntry


def test_latest_daily_bar_dates_uses_single_aggregation_and_returns_max_date(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "dates.sqlite3")
    t1 = datetime(2026, 12, 1, 15, 0)
    t2 = datetime(2026, 12, 8, 15, 0)
    repo.upsert_securities([
        Security(ts_code="600519.SH", name="贵州茅台"),
        Security(ts_code="000001.SZ", name="平安银行"),
    ])
    repo.upsert_sources([
        SourceReference(source_id="src-1", source_type="market", title="日线", published_at=t2),
    ])
    repo.upsert_daily_bars([
        DailyBar(ts_code="600519.SH", traded_at=t1, open=10, high=11, low=9, close=10.5, volume=100, source_id="src-1"),
        DailyBar(ts_code="600519.SH", traded_at=t2, open=11, high=12, low=10, close=11.5, volume=200, source_id="src-1"),
        DailyBar(ts_code="000001.SZ", traded_at=t1, open=10, high=11, low=9, close=10.2, volume=300, source_id="src-1"),
    ])

    dates = repo.latest_daily_bar_dates()

    assert dates == {"600519.SH": t2, "000001.SZ": t1}


def test_screener_snapshot_bulk_upsert_and_paginated_filtering(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "screener.sqlite3")
    now = datetime(2026, 12, 8, 15, 0)
    rows = [
        ScreenerSnapshotRow(
            ts_code="600519.SH", name="贵州茅台", industry_name="白酒",
            latest_price=1520.0, change_percent=2.3, turnover_rate=0.5, volume=10000.0, amount=1.5e9,
            pe_ttm=22.0, pb=7.5, hot_rank=3, is_csi300=True, in_watchlist=True,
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
            reason="事件未覆盖", data_gaps=("事件数据未覆盖",), as_of=now, updated_at=now,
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
    ]
    written = repo.bulk_upsert_screener_snapshots(rows)
    assert written == 3

    all_page = repo.query_screener(scope="all", sort="score_desc", page=1, page_size=2)
    assert all_page.total == 3
    assert [item.ts_code for item in all_page.items] == ["600519.SH", "300750.SZ"]
    assert all_page.industries == ("白酒", "电池", "化工") or set(all_page.industries) == {"白酒", "电池", "化工"}
    assert all_page.summary["total_count"] == 3
    assert all_page.summary["eligible_count"] == 2
    assert all_page.summary["strong_count"] == 1
    assert all_page.summary["hard_risk_count"] == 1
    assert all_page.summary["watchlist_count"] == 1

    # Filter: exclude hard risk + search by name
    filtered = repo.query_screener(scope="all", query="宁德", exclude_hard_risk=True)
    assert [item.ts_code for item in filtered.items] == ["300750.SZ"]

    # Scope: watchlist and hot sort
    wl = repo.query_screener(scope="watchlist")
    assert [item.ts_code for item in wl.items] == ["600519.SH"]

    hot = repo.query_screener(scope="hot", sort="hot_asc")
    assert [item.ts_code for item in hot.items] == ["300750.SZ", "600519.SH"]

    # Sync watchlist toggle reflects immediately
    repo.sync_screener_watchlist_flag("300750.SZ", True)
    wl_after = repo.query_screener(scope="watchlist")
    assert {item.ts_code for item in wl_after.items} == {"600519.SH", "300750.SZ"}


def test_hot_stocks_replace_and_list(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "hot.sqlite3")
    now = datetime(2026, 12, 8, 15, 0)
    items = [
        HotStockItem(
            category="popularity", rank=1, ts_code="300750.SZ", name="宁德时代",
            industry_name="电池", latest_price=245.0, change_percent=4.8, amount=5.2e9,
            score=71.0, rating="适度关注", hard_risk_triggered=False,
            risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
            source_id="src-hot", as_of=now, updated_at=now,
        ),
        HotStockItem(
            category="popularity", rank=2, ts_code="600519.SH", name="贵州茅台",
            industry_name="白酒", latest_price=1520.0, change_percent=2.3, amount=1.5e9,
            score=84.5, rating="强烈关注", hard_risk_triggered=False,
            risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
            source_id="src-hot", as_of=now, updated_at=now,
        ),
    ]
    assert repo.replace_hot_stocks("popularity", items) == 2
    listed = repo.list_hot_stocks()
    assert [item.ts_code for item in listed["popularity"]] == ["300750.SZ", "600519.SH"]
    assert listed["amount"] == []


def test_research_jobs_lifecycle_persists_in_sqlite(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "jobs.sqlite3")
    now = datetime(2026, 12, 8, 15, 0)
    created = repo.create_research_job(job_id="job-1", ts_code="600519.SH", name="贵州茅台", created_at=now)
    assert isinstance(created, ResearchJob)
    assert created.status == "queued"

    running = repo.update_research_job("job-1", status="running", stage="enriching_facts", started_at=now, updated_at=now)
    assert running.status == "running"
    assert running.stage == "enriching_facts"

    done = repo.update_research_job(
        "job-1", status="succeeded", stage="completed", run_id="run-99",
        notification_id="notice-99", completed_at=now, updated_at=now,
    )
    assert done.status == "succeeded"
    assert done.run_id == "run-99"
    fetched = repo.get_research_job("job-1")
    assert fetched is not None and fetched.notification_id == "notice-99"
    recent = repo.list_research_jobs(limit=5)
    assert [item.job_id for item in recent] == ["job-1"]


def test_readonly_legacy_database_without_new_tables_falls_back_cleanly(tmp_path) -> None:
    """Old read-only SQLite files missing new tables must not crash GET queries."""
    db_path = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(db_path)
    conn.executescript(
        """
        CREATE TABLE securities (ts_code TEXT PRIMARY KEY, name TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE watchlist (ts_code TEXT PRIMARY KEY, name TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, added_at TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '');
        CREATE TABLE daily_bars (ts_code TEXT NOT NULL, traded_at TEXT NOT NULL, open REAL, high REAL, low REAL, close REAL, volume REAL, source_id TEXT, PRIMARY KEY (ts_code, traded_at));
        CREATE TABLE research_scorecards (scorecard_id TEXT PRIMARY KEY, ts_code TEXT NOT NULL, style TEXT NOT NULL, as_of TEXT NOT NULL, scorecard_json TEXT NOT NULL, created_at TEXT NOT NULL);
        """
    )
    conn.commit()
    conn.close()

    ro_repo = SQLiteRepository(db_path, read_only=True)
    assert ro_repo.query_screener().total == 0
    assert ro_repo.list_hot_stocks()["popularity"] == []
    assert ro_repo.list_research_jobs() == []
    assert ro_repo.get_research_job("missing") is None


def test_screener_supports_dynamic_three_style_switching_without_db_mutation(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "styles.sqlite3")
    now = datetime(2026, 12, 9, 15, 0)
    rows = [
        # Short-term momentum leader: strong technical (90), healthy liquidity/position (82)
        ScreenerSnapshotRow(
            ts_code="002268.SZ", name="卫士通", industry_name="软件",
            latest_price=22.5, change_percent=9.9, turnover_rate=8.0, volume=100000.0, amount=2e9,
            pe_ttm=80.0, pb=6.0, hot_rank=1, is_csi300=False, in_watchlist=False,
            score=59.8, rating="看多", coverage_rate=1.0, hard_risk_triggered=False,
            risk_penalty=0.0, risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
            risk_qualified_wording="未发现已验证熔断项。",
            reason="技术强", data_gaps=(), as_of=now, updated_at=now,
            technical_score=90.0, fundamental_score=30.0, valuation_score=20.0,
            event_delta=0.0, technical_rating="强烈看多",
            liquidity_position_score=82.0, risk_lowvol_score=30.0,
        ),
        # Long-term value leader: strong fundamental (92), cheap valuation (90), calm low-vol (92)
        ScreenerSnapshotRow(
            ts_code="600519.SH", name="贵州茅台", industry_name="白酒",
            latest_price=1500.0, change_percent=-1.2, turnover_rate=0.4, volume=20000.0, amount=3e9,
            pe_ttm=16.0, pb=5.0, hot_rank=5, is_csi300=True, in_watchlist=True,
            score=59.5, rating="看多", coverage_rate=1.0, hard_risk_triggered=False,
            risk_penalty=0.0, risk_label="未发现已验证硬风险熔断", risk_tone="uncovered",
            risk_qualified_wording="未发现已验证熔断项。",
            reason="基本面强", data_gaps=(), as_of=now, updated_at=now,
            technical_score=20.0, fundamental_score=92.0, valuation_score=90.0,
            event_delta=0.0, technical_rating="强烈看空",
            liquidity_position_score=70.0, risk_lowvol_score=92.0,
        ),
    ]
    repo.bulk_upsert_screener_snapshots(rows)

    mom_page = repo.query_screener(style="momentum", sort="score_desc")
    assert [r.ts_code for r in mom_page.items] == ["002268.SZ", "600519.SH"]
    # attention_v4_short_momentum (55/25/10/10):
    # 002268.SZ = 0.55*90 + 0.25*82 + 0.10*30 + 0.10*20 = 75.0 (看多)
    # 600519.SH = 0.55*20 + 0.25*70 + 0.10*92 + 0.10*90 = 46.7 (中立)
    assert mom_page.items[0].score == 75.0
    assert mom_page.items[0].rating == "看多"
    assert mom_page.items[1].score == 46.7
    assert mom_page.items[1].rating == "中立"
    assert mom_page.items[0].technical_rating == "强烈看多"
    assert mom_page.summary["eligible_count"] == 1

    val_page = repo.query_screener(style="value", sort="score_desc")
    assert [r.ts_code for r in val_page.items] == ["600519.SH", "002268.SZ"]
    # attention_v4_value_lowvol (15/35/25/25):
    # 600519.SH = 0.15*20 + 0.35*92 + 0.25*90 + 0.25*92 = 80.7 (强烈看多)
    # 002268.SZ = 0.15*90 + 0.35*30 + 0.25*20 + 0.25*30 = 36.5 (看空)
    assert val_page.items[0].score == 80.7
    assert val_page.items[0].rating == "强烈看多"
    assert val_page.items[1].score == 36.5
    assert val_page.items[1].rating == "看空"
    assert val_page.summary["eligible_count"] == 1

