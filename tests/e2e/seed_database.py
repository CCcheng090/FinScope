"""Create the disposable, provider-free SQLite fixture used by browser E2E."""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from pathlib import Path

from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.research import (
    AttentionRating,
    IndustryKind,
    ResearchScorecard,
    ResearchStyle,
)
from finscope.storage import SQLiteRepository
from finscope.watchlist import WatchlistEntry


CODE = "600519.SH"
AS_OF = datetime(2026, 7, 25, 18, 0)


def main() -> None:
    database_path = Path(os.environ["FINSCOPE_DATABASE_PATH"])
    database_path.parent.mkdir(parents=True, exist_ok=True)
    database_path.unlink(missing_ok=True)
    repository = SQLiteRepository(database_path)
    repository.upsert_securities([Security(ts_code=CODE, name="贵州茅台")])
    repository.upsert_security_directory([Security(ts_code=CODE, name="贵州茅台")])
    repository.upsert_watchlist_entry(WatchlistEntry(ts_code=CODE, name="贵州茅台"))
    repository.upsert_sources([SourceReference(
        source_id="e2e-market-cache",
        source_type="market",
        title="E2E 本地日线缓存",
        published_at=AS_OF,
        excerpt="受控浏览器测试缓存，不含外部请求。",
    )])
    repository.upsert_daily_bars([
        DailyBar(
            ts_code=CODE,
            traded_at=AS_OF - timedelta(days=19 - index),
            open=100 + index,
            high=101 + index,
            low=99 + index,
            close=100 + index,
            volume=1000 + index * 10,
            source_id="e2e-market-cache",
        )
        for index in range(20)
    ])
    repository.save_scorecards([ResearchScorecard(
        ts_code=CODE,
        as_of=AS_OF,
        style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.UNKNOWN,
        score=64,
        rating=AttentionRating.MODERATE,
        coverage_rate=0.6,
        factor_scores={
            "fundamental": None,
            "valuation": None,
            "technical": 64,
            "event": None,
        },
        hard_risk_triggered=False,
        data_gaps=("财务数据未覆盖",),
        risk_not_covered=("质押",),
        source_ids=("e2e-market-cache",),
        policy_version="attention-v2",
        deep_research_eligible=True,
    )])


if __name__ == "__main__":
    main()
