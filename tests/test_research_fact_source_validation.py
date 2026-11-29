from __future__ import annotations

from datetime import datetime

import pytest

from finscope.models import SourceReference
from finscope.research import FinancialSnapshot, IndustryKind, IndustryProfile
from finscope.storage import SQLiteRepository


NOW = datetime(2026, 7, 25)


def _snapshot(source_id: str) -> FinancialSnapshot:
    return FinancialSnapshot(
        report_period_end=datetime(2026, 3, 31),
        published_at=datetime(2026, 4, 30),
        source_id=source_id,
        revenue_yoy=10,
        net_profit_yoy=10,
        roe=10,
        operating_cashflow=1,
        debt_to_asset=40,
    )


def _profile(source_id: str) -> IndustryProfile:
    return IndustryProfile(
        ts_code="000001.SZ",
        industry_name="食品饮料",
        industry_kind=IndustryKind.NON_FINANCIAL,
        source_id=source_id,
        updated_at=NOW,
    )


def _save_source(repository: SQLiteRepository, source_id: str) -> None:
    repository.upsert_sources([
        SourceReference(
            source_id=source_id,
            source_type="demo",
            title=source_id,
            published_at=NOW,
        )
    ])


def test_financial_snapshot_requires_a_resolvable_source_id(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "facts.sqlite3")

    with pytest.raises(ValueError, match="unresolvable source IDs: missing-financial"):
        repository.save_financial_snapshot("000001.SZ", _snapshot("missing-financial"))


def test_industry_profile_requires_a_resolvable_source_id(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "facts.sqlite3")

    with pytest.raises(ValueError, match="unresolvable source IDs: missing-industry"):
        repository.save_industry_profile(_profile("missing-industry"))


def test_source_backed_financial_and_industry_facts_reopen(tmp_path) -> None:
    database = tmp_path / "facts.sqlite3"
    repository = SQLiteRepository(database)
    snapshot = _snapshot("financial-1")
    profile = _profile("industry-1")
    _save_source(repository, snapshot.source_id)
    _save_source(repository, profile.source_id)

    repository.save_financial_snapshot("000001.SZ", snapshot)
    repository.save_industry_profile(profile)

    reopened = SQLiteRepository(database)
    assert reopened.get_financial_snapshot("000001.SZ") == snapshot
    assert reopened.get_industry_profile("000001.SZ") == profile
