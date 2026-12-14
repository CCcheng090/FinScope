"""TDD tests for Baostock free quarterly financial fallback provider."""

from __future__ import annotations

from datetime import datetime

from finscope.research import FactAvailability
from finscope.services.baostock_financial import BaostockFinancialProvider
from finscope.services.financial_refresh import FinancialFetch, FinancialRefreshService
from finscope.storage import SQLiteRepository


class _FakeResult:
    def __init__(self, fields: list[str], rows: list[list[str]], error_code: str = "0") -> None:
        self.fields = fields
        self._rows = rows
        self._idx = -1
        self.error_code = error_code

    def next(self) -> bool:
        self._idx += 1
        return self._idx < len(self._rows)

    def get_row_data(self) -> list[str]:
        return self._rows[self._idx]


class _FakeBaostock:
    def __init__(self) -> None:
        self.logged_in = False
        self.logouts = 0

    def login(self):
        self.logged_in = True
        return type("Login", (), {"error_code": "0"})()

    def logout(self):
        self.logouts += 1
        self.logged_in = False

    def query_profit_data(self, *, code: str, year: int, quarter: int):
        fields = ["code", "pubDate", "statDate", "roeAvg", "npMargin", "gpMargin", "netProfit", "epsTTM", "MBRevenue", "totalShare", "liqaShare"]
        if (year, quarter) == (2026, 3):
            return _FakeResult(fields, [[code, "2026-10-30", "2026-09-30", "0.142", "0.095", "0.285", "500000000", "0.85", "6000000000", "1000000000", "900000000"]])
        if (year, quarter) == (2025, 3):
            return _FakeResult(fields, [[code, "2025-10-30", "2025-09-30", "0.120", "0.088", "0.260", "400000000", "0.70", "5000000000", "1000000000", "900000000"]])
        return _FakeResult(fields, [])

    def query_growth_data(self, *, code: str, year: int, quarter: int):
        fields = ["code", "pubDate", "statDate", "YOYEquity", "YOYAsset", "YOYNI", "YOYEPSBasic", "YOYPNI"]
        if (year, quarter) == (2026, 3):
            return _FakeResult(fields, [[code, "2026-10-30", "2026-09-30", "0.08", "0.11", "0.25", "0.21", "0.24"]])
        return _FakeResult(fields, [])

    def query_balance_data(self, *, code: str, year: int, quarter: int):
        fields = ["code", "pubDate", "statDate", "currentRatio", "quickRatio", "cashRatio", "YOYLiability", "liabilityToAsset", "assetToEquity"]
        if (year, quarter) == (2026, 3):
            return _FakeResult(fields, [[code, "2026-10-30", "2026-09-30", "2.1", "1.7", "0.85", "0.05", "0.412", "1.7"]])
        return _FakeResult(fields, [])

    def query_cash_flow_data(self, *, code: str, year: int, quarter: int):
        fields = ["code", "pubDate", "statDate", "CAToAsset", "NCAToAsset", "tangibleAssetToAsset", "ebitToInterest", "CFOToOR", "CFOToNP", "CFOToGr"]
        if (year, quarter) == (2026, 3):
            return _FakeResult(fields, [[code, "2026-10-30", "2026-09-30", "0.65", "0.35", "0.55", "8.2", "0.12", "1.44", "0.12"]])
        return _FakeResult(fields, [])


def test_baostock_financial_provider_maps_ratios_and_computes_auditable_yoy_and_ocf() -> None:
    bs = _FakeBaostock()
    provider = BaostockFinancialProvider(client=bs)
    now = datetime(2026, 12, 9, 0, 15)

    result = provider.fetch_financial("002131.SZ", checked_at=now)

    assert result.availability is FactAvailability.AVAILABLE
    assert result.provider == "Baostock"
    assert result.snapshot is not None
    assert result.source is not None
    assert result.snapshot.source_id == result.source.source_id
    assert result.snapshot.report_period_end == datetime(2026, 9, 30)
    assert result.snapshot.published_at == datetime(2026, 10, 30)
    assert round(result.snapshot.roe or 0, 2) == 14.2
    assert round(result.snapshot.net_profit_yoy or 0, 2) == 24.0
    assert round(result.snapshot.revenue_yoy or 0, 2) == 20.0
    assert round(result.snapshot.debt_to_asset or 0, 2) == 41.2
    assert round(result.snapshot.operating_cashflow or 0, 2) == 720_000_000.0
    assert result.snapshot.operating_cashflow_unit == "CNY"
    assert round(result.snapshot.current_ratio or 0, 2) == 2.1
    assert bs.logouts == 1


def test_financial_refresh_service_falls_back_to_baostock_when_tushare_and_akshare_fail(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "fin.sqlite3")
    now = datetime(2026, 12, 9, 0, 15)

    class _Unavailable:
        def __init__(self, name: str) -> None:
            self.name = name

        def fetch_financial(self, ts_code: str, *, checked_at: datetime) -> FinancialFetch:
            return FinancialFetch(self.name, "fin", FactAvailability.UNAVAILABLE, checked_at, error_code="permission_denied")

    service = FinancialRefreshService(
        repo,
        _Unavailable("Tushare"),
        _Unavailable("AKShare"),
        extra_fallbacks=(BaostockFinancialProvider(client=_FakeBaostock()),),
    )

    outcome = service.refresh("002131.SZ", checked_at=now)

    assert outcome.cache_state == "refreshed"
    assert outcome.used_provider == "Baostock"
    assert len(outcome.attempts) == 3
    saved = repo.get_financial_snapshot("002131.SZ")
    assert saved is not None
    assert saved.report_period_end == datetime(2026, 9, 30)
