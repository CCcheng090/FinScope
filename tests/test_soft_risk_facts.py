from __future__ import annotations

from datetime import datetime

from finscope.research import FactAvailability
from finscope.services.soft_risk_facts import SoftRiskFactsProvider


NOW = datetime(2026, 7, 27, 15, 0)


class _Frame:
    def __init__(self, rows: int) -> None:
        self._rows = rows

    def __len__(self) -> int:
        return self._rows


class _TushareClient:
    def share_float(self, *, ts_code: str):
        assert ts_code == "002354.SZ"
        return _Frame(3)


class _AKShare:
    @staticmethod
    def stock_gpzy_individual_pledge_ratio_detail_em(*, symbol: str):
        assert symbol == "002354"
        return _Frame(2)

    @staticmethod
    def stock_shareholder_change_ths(*, symbol: str):
        assert symbol == "002354"
        return _Frame(1)


def test_soft_risk_provider_returns_three_auditable_coverage_statuses() -> None:
    facts = SoftRiskFactsProvider(
        tushare_client=_TushareClient(), akshare_module=_AKShare(),
    ).fetch("002354.SZ", checked_at=NOW)

    assert [item.endpoint for item in facts.statuses] == [
        "individual_pledge", "shareholder_change", "share_float",
    ]
    assert all(item.availability is FactAvailability.AVAILABLE for item in facts.statuses)
    assert len(facts.sources) == 3
    assert all(status.source_ids for status in facts.statuses)


def test_soft_risk_provider_marks_only_the_failed_source_unavailable() -> None:
    class _FailingAKShare(_AKShare):
        @staticmethod
        def stock_shareholder_change_ths(*, symbol: str):
            raise RuntimeError("provider unavailable")

    facts = SoftRiskFactsProvider(
        tushare_client=_TushareClient(), akshare_module=_FailingAKShare(),
    ).fetch("002354.SZ", checked_at=NOW)

    changes = next(item for item in facts.statuses if item.endpoint == "shareholder_change")
    assert changes.availability is FactAvailability.UNAVAILABLE
    assert not changes.source_ids
    assert len(facts.sources) == 2


def test_soft_risk_provider_uses_akshare_unlock_fallback_when_tushare_is_rate_limited() -> None:
    class _RateLimitedTushare:
        def share_float(self, *, ts_code: str):
            raise RuntimeError("rate limited")

    class _AKShareWithUnlock(_AKShare):
        @staticmethod
        def stock_restricted_release_queue_sina(*, symbol: str):
            assert symbol == "002354"
            return _Frame(4)

    facts = SoftRiskFactsProvider(
        tushare_client=_RateLimitedTushare(), akshare_module=_AKShareWithUnlock(),
    ).fetch("002354.SZ", checked_at=NOW)

    unlock = next(item for item in facts.statuses if item.endpoint == "share_float")
    assert unlock.availability is FactAvailability.AVAILABLE
    assert unlock.provider == "AKShare"
    assert len(facts.sources) == 3
