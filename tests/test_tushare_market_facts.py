from __future__ import annotations

from datetime import datetime

from finscope.research import FactAvailability, FactDomain, IndustryKind
from finscope.services.tushare_market_facts import TushareMarketFactsProvider


class Frame:
    def __init__(self, rows):
        self.rows = rows

    def to_dict(self, orient):
        assert orient == "records"
        return self.rows


class Client:
    def stock_basic(self, **_kwargs):
        return Frame([{"ts_code": "002156.SZ", "industry": "通信设备"}])

    def daily_basic(self, **_kwargs):
        return Frame([{"ts_code": "002156.SZ", "trade_date": "20260724", "pe_ttm": 35.2, "pb": 4.1}])

    def anns(self, **_kwargs):
        return Frame([{"ts_code": "002156.SZ", "ann_date": "20260720", "end_date": "20260630", "ann_type": "半年度业绩预告"}])


class StockBasicFailsClient(Client):
    def stock_basic(self, **_kwargs):
        raise RuntimeError("stock_basic unavailable")


class DailyBasicFailsClient(Client):
    def daily_basic(self, **_kwargs):
        raise RuntimeError("daily_basic unavailable")


class BothProfileRequestsFailClient(Client):
    def stock_basic(self, **_kwargs):
        raise RuntimeError("stock_basic unavailable")

    def daily_basic(self, **_kwargs):
        raise RuntimeError("daily_basic unavailable")


class SecurityNameClient(Client):
    def stock_basic(self, **kwargs):
        if kwargs.get("fields") == "ts_code,name":
            return Frame([{"ts_code": "002156.SZ", "name": "通富微电"}])
        return super().stock_basic(**kwargs)


class STSecurityNameClient(SecurityNameClient):
    def stock_basic(self, **kwargs):
        if kwargs.get("fields") == "ts_code,name":
            return Frame([{"ts_code": "002156.SZ", "name": "*ST通富"}])
        return super().stock_basic(**kwargs)


class SecurityNameFailsClient(Client):
    def stock_basic(self, **_kwargs):
        raise RuntimeError("stock_basic unavailable")


def test_tushare_profile_persists_verified_industry_and_raw_valuation_with_audit_status() -> None:
    facts = TushareMarketFactsProvider(client=Client()).fetch_profile(
        "002156.SZ", checked_at=datetime(2026, 7, 26),
    )

    assert facts.industry is not None
    assert facts.industry.industry_name == "通信设备"
    assert facts.industry.industry_kind is IndustryKind.NON_FINANCIAL
    assert facts.valuation is not None
    assert facts.valuation.pe_ttm == 35.2
    assert facts.valuation.industry_pe_percentile is None
    assert {status.domain.value: status.availability for status in facts.statuses} == {
        "industry": FactAvailability.AVAILABLE,
        "valuation": FactAvailability.AVAILABLE,
    }
    assert facts.sources[0].source_id.startswith("tushare-market-profile-002156.SZ-")


def test_tushare_profile_keeps_source_backed_valuation_when_industry_request_fails() -> None:
    facts = TushareMarketFactsProvider(client=StockBasicFailsClient()).fetch_profile(
        "002156.SZ", checked_at=datetime(2026, 7, 26),
    )

    statuses = {status.domain.value: status for status in facts.statuses}
    assert facts.industry is None
    assert facts.valuation is not None
    assert facts.valuation.pe_ttm == 35.2
    assert facts.valuation.pb == 4.1
    assert facts.sources
    assert statuses["industry"].availability is FactAvailability.UNAVAILABLE
    assert statuses["valuation"].availability is FactAvailability.AVAILABLE
    assert statuses["industry"].source_ids == ()
    assert statuses["valuation"].source_ids


def test_tushare_profile_keeps_industry_when_valuation_request_fails() -> None:
    facts = TushareMarketFactsProvider(client=DailyBasicFailsClient()).fetch_profile(
        "002156.SZ", checked_at=datetime(2026, 7, 26),
    )

    statuses = {status.domain.value: status for status in facts.statuses}
    assert facts.industry is not None
    assert facts.industry.industry_name == "通信设备"
    assert facts.valuation is None
    assert statuses["industry"].availability is FactAvailability.AVAILABLE
    assert statuses["valuation"].availability is FactAvailability.UNAVAILABLE
    assert statuses["industry"].source_ids
    assert statuses["valuation"].source_ids == ()


def test_tushare_profile_returns_no_facts_or_sources_when_both_requests_fail() -> None:
    facts = TushareMarketFactsProvider(client=BothProfileRequestsFailClient()).fetch_profile(
        "002156.SZ", checked_at=datetime(2026, 7, 26),
    )

    statuses = {status.domain.value: status for status in facts.statuses}
    assert facts.industry is None
    assert facts.valuation is None
    assert facts.sources == ()
    assert statuses["industry"].availability is FactAvailability.UNAVAILABLE
    assert statuses["valuation"].availability is FactAvailability.UNAVAILABLE
    assert statuses["industry"].source_ids == ()
    assert statuses["valuation"].source_ids == ()


def test_tushare_announcements_are_saved_as_official_evidence_without_assigning_risk_impact() -> None:
    facts = TushareMarketFactsProvider(client=Client()).fetch_announcements(
        "002156.SZ", checked_at=datetime(2026, 7, 26),
    )

    assert facts.status.availability is FactAvailability.AVAILABLE
    assert facts.events[0].kind == "official_announcement"
    assert facts.events[0].deterministic_impact is None
    assert facts.sources[0].source_type == "announcement"


def test_tushare_security_name_is_auditable_hard_risk_fact() -> None:
    facts = TushareMarketFactsProvider(client=SecurityNameClient()).fetch_security_name(
        "002156.SZ", checked_at=datetime(2026, 7, 26, 9, 30),
    )

    assert facts.security_name is not None
    assert facts.security_name.name == "通富微电"
    assert facts.security_name.verified is True
    assert facts.sources[0].source_id == facts.security_name.source_id
    assert facts.status.domain is FactDomain.HARD_RISK
    assert facts.status.availability is FactAvailability.AVAILABLE
    assert facts.status.source_ids == (facts.security_name.source_id,)


def test_tushare_st_security_name_remains_verifiable_for_risk_check() -> None:
    facts = TushareMarketFactsProvider(client=STSecurityNameClient()).fetch_security_name(
        "002156.SZ", checked_at=datetime(2026, 7, 26),
    )

    assert facts.security_name is not None
    assert facts.security_name.name == "*ST通富"


def test_tushare_security_name_failure_records_unavailable_without_a_fact() -> None:
    facts = TushareMarketFactsProvider(client=SecurityNameFailsClient()).fetch_security_name(
        "002156.SZ", checked_at=datetime(2026, 7, 26),
    )

    assert facts.security_name is None
    assert facts.sources == ()
    assert facts.status.domain is FactDomain.HARD_RISK
    assert facts.status.availability is FactAvailability.UNAVAILABLE
    assert facts.status.source_ids == ()
