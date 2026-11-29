from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from finscope.data import DailyBar, Security
from finscope.models import SourceReference
from finscope.research import (
    FinancialSnapshot,
    IndustryKind,
    IndustryProfile,
    ValuationSnapshot,
    VerifiedRiskPenalty,
)
from finscope.services import scan_watchlist_from_cache
from finscope.storage import SQLiteRepository
from finscope.watchlist import WatchlistEntry


NOW = datetime(2026, 7, 25, 15, 0)
SECURITY = Security(ts_code="600519.SH", name="贵州茅台")


def _sources() -> list[SourceReference]:
    return [
        SourceReference(source_id=source_id, source_type=source_type, title=title, published_at=NOW)
        for source_id, source_type, title in (
            ("market-1", "market", "日线行情"),
            ("financial-1", "financial", "一季报"),
            ("industry-1", "financial", "行业分类"),
            ("valuation-1", "financial", "行业估值分位"),
            ("soft-risk-1", "announcement", "已验证软风险事项"),
        )
    ]


def _ready_repository(path) -> SQLiteRepository:
    repository = SQLiteRepository(path)
    repository.upsert_securities([SECURITY])
    repository.upsert_sources(_sources())
    repository.upsert_daily_bars([
        DailyBar(
            ts_code=SECURITY.ts_code,
            traded_at=NOW - timedelta(days=59 - index),
            open=100 + index,
            high=101 + index,
            low=99 + index,
            close=100.5 + index,
            volume=1000,
            source_id="market-1",
        )
        for index in range(60)
    ])
    repository.save_industry_profile(IndustryProfile(
        ts_code=SECURITY.ts_code,
        industry_name="白酒",
        industry_kind=IndustryKind.NON_FINANCIAL,
        source_id="industry-1",
        updated_at=NOW,
    ))
    repository.save_financial_snapshot(SECURITY.ts_code, FinancialSnapshot(
        report_period_end=datetime(2026, 3, 31),
        published_at=datetime(2026, 4, 30),
        source_id="financial-1",
        revenue_yoy=20,
        net_profit_yoy=20,
        roe=20,
        operating_cashflow=1_000_000,
        operating_cashflow_unit="CNY",
        debt_to_asset=20,
    ))
    repository.save_valuation_snapshot(ValuationSnapshot(
        ts_code=SECURITY.ts_code,
        as_of=NOW,
        source_ids=("valuation-1",),
        pe_ttm=20,
        pb=5,
        industry_name="白酒",
        industry_pe_percentile=0.2,
        industry_pb_percentile=0.3,
    ))
    return repository


def _scan(repository: SQLiteRepository):
    return scan_watchlist_from_cache(
        repository,
        [WatchlistEntry(ts_code=SECURITY.ts_code, name=SECURITY.name)],
        as_of=NOW,
    ).scorecards[0]


def test_verified_risk_penalty_persists_after_reopen_and_is_applied_to_cached_scan(tmp_path) -> None:
    database_path = tmp_path / "p2-risk-penalty.sqlite3"
    repository = _ready_repository(database_path)
    penalty = VerifiedRiskPenalty(
        code="verified_pledge_concentration",
        label="已验证的高比例质押风险",
        points=7,
        source_id="soft-risk-1",
    )

    assert repository.upsert_verified_risk_penalties(SECURITY.ts_code, [penalty]) == 1
    reopened = SQLiteRepository(database_path)
    assert reopened.list_verified_risk_penalties(SECURITY.ts_code) == [penalty]

    card = _scan(reopened)

    assert card.risk_penalty == 7
    assert card.base_score - card.score == 7
    assert card.risk_penalty_source_ids == ("soft-risk-1",)
    assert "soft-risk-1" in card.source_ids


def test_absent_soft_risk_penalties_do_not_create_a_fake_deduction_and_remain_a_coverage_gap(tmp_path) -> None:
    repository = _ready_repository(tmp_path / "p2-no-risk-penalty.sqlite3")

    card = _scan(repository)

    assert card.risk_penalty == 0
    assert card.risk_penalty_source_ids == ()
    assert "可扣分软风险未覆盖" in card.risk_not_covered


def test_cached_scan_does_not_score_valuation_when_its_audit_source_was_removed(tmp_path) -> None:
    repository = _ready_repository(tmp_path / "p2-missing-valuation-source.sqlite3")
    verified = ValuationSnapshot(
        ts_code=SECURITY.ts_code,
        as_of=NOW,
        source_ids=("valuation-1",),
        pe_ttm=20,
        pb=5,
        industry_name="白酒",
        industry_pe_percentile=0.2,
        industry_pb_percentile=0.3,
        valuation_method="tushare_daily_basic_exact_industry",
        valuation_method_version="v1",
        pe_peer_count=10,
        pb_peer_count=10,
        peer_evidence_source_id="valuation-1",
    )
    repository.save_valuation_snapshot(verified)
    with repository._connection() as connection:
        connection.execute("DELETE FROM sources WHERE source_id = ?", ("valuation-1",))
        connection.commit()

    card = _scan(repository)

    assert card.factor_scores["valuation"] is None
    assert card.factor_details["valuation"]["source_ids"] == ()


def test_verified_risk_penalty_rejects_an_unresolvable_source_id(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "p2-unresolved-risk-penalty.sqlite3")

    with pytest.raises(ValueError, match="unresolvable source IDs: missing-risk-source"):
        repository.upsert_verified_risk_penalties("600519.SH", [VerifiedRiskPenalty(
            code="verified_risk",
            label="已验证风险",
            points=3,
            source_id="missing-risk-source",
        )])
