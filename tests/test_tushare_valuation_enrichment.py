from __future__ import annotations

from datetime import datetime

from finscope.models import SourceReference
from finscope.research import (
    FactAvailability,
    IndustryKind,
    IndustryProfile,
    SourceStatus,
    ValuationSnapshot,
)
from finscope.services.tushare_valuation_enrichment import (
    TushareValuationEnrichmentService,
)
from finscope.services.actions import ActionService
from finscope.config import Settings
from finscope.storage import SQLiteRepository


class Frame:
    def __init__(self, rows):
        self.rows = rows

    def to_dict(self, orient):
        assert orient == "records"
        return self.rows


class DailyBasicClient:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def daily_basic(self, **kwargs):
        self.calls.append(kwargs)
        return Frame(self.rows)


class FailingDailyBasicClient:
    def daily_basic(self, **_kwargs):
        raise RuntimeError("provider detail must not escape")


def _save_profile(repository, ts_code: str, industry: str, when: datetime) -> None:
    source_id = f"industry-{ts_code}"
    repository.upsert_sources([
        SourceReference(source_id=source_id, source_type="financial", title=industry, published_at=when)
    ])
    repository.save_industry_profile(IndustryProfile(
        ts_code=ts_code,
        industry_name=industry,
        industry_kind=IndustryKind.NON_FINANCIAL,
        source_id=source_id,
        updated_at=when,
    ))


def _save_peer_profile(repository, ts_code: str, industry: str, when: datetime) -> None:
    source_id = f"peer-industry-{ts_code}"
    repository.upsert_sources([
        SourceReference(source_id=source_id, source_type="financial", title=industry, published_at=when)
    ])
    repository.save_peer_industry_profile(IndustryProfile(
        ts_code=ts_code,
        industry_name=industry,
        industry_kind=IndustryKind.NON_FINANCIAL,
        source_id=source_id,
        updated_at=when,
    ))


def _rows(target: str, *, target_pe=20.0, target_pb=2.0, count=10):
    return [
        {"ts_code": target, "trade_date": "20260724", "pe_ttm": target_pe, "pb": target_pb},
        *[
            {"ts_code": f"{index:06d}.SZ", "trade_date": "20260724", "pe_ttm": 10 + index, "pb": 1 + index / 10}
            for index in range(1, count + 1)
        ],
    ]


def test_insufficient_verified_peer_cache_does_not_create_valuation_snapshot(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    when = datetime(2026, 7, 24)
    target = "600519.SH"
    _save_profile(repository, target, "白酒", when)
    repository.upsert_sources([
        SourceReference(source_id="raw-valuation", source_type="financial", title="原始估值", published_at=when)
    ])
    raw_snapshot = ValuationSnapshot(
        ts_code=target, as_of=when, source_ids=("raw-valuation",), pe_ttm=20, pb=2,
        industry_name="白酒",
    )
    repository.save_valuation_snapshot(raw_snapshot)
    for index in range(1, 10):
        _save_profile(repository, f"{index:06d}.SZ", "白酒", when)

    result = TushareValuationEnrichmentService(
        repository, client=DailyBasicClient(_rows(target, count=10))
    ).enrich(target, as_of=when)

    assert result.snapshot is None
    assert result.status.availability is FactAvailability.EMPTY
    assert repository.get_valuation_snapshot(target) == raw_snapshot


def test_ten_verified_same_industry_peers_produce_auditable_percentiles(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    when = datetime(2026, 7, 24)
    target = "600519.SH"
    _save_profile(repository, target, "白酒", when)
    for index in range(1, 11):
        _save_profile(repository, f"{index:06d}.SZ", "白酒", when)

    client = DailyBasicClient(_rows(target, count=10))
    result = TushareValuationEnrichmentService(repository, client=client).enrich(target, as_of=when)

    assert result.snapshot is not None
    assert result.snapshot.industry_name == "白酒"
    assert result.snapshot.industry_pe_percentile == 1.0
    assert result.snapshot.industry_pb_percentile == 1.0
    assert result.snapshot.valuation_method == "tushare_daily_basic_exact_industry"
    assert result.snapshot.valuation_method_version == "v1"
    assert result.snapshot.pe_peer_count == result.snapshot.pb_peer_count == 10
    assert result.snapshot.peer_evidence_source_id == result.source.source_id
    assert result.source is not None
    assert '"industry_name":"白酒"' in result.source.excerpt
    assert '"pe_peer_count":10' in result.source.excerpt
    assert result.status.availability is FactAvailability.AVAILABLE
    assert result.snapshot.source_ids == (result.source.source_id,)
    assert client.calls == [
        {"ts_code": target, "end_date": "20260724", "fields": "ts_code,trade_date,pe_ttm,pb"},
        {"trade_date": "20260724", "fields": "ts_code,trade_date,pe_ttm,pb"},
    ]


def test_peer_enrichment_uses_canonical_peer_taxonomy_without_overwriting_display_industry(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    when = datetime(2026, 7, 24)
    target = "002969.SZ"
    _save_profile(repository, target, "包装印刷", when)
    _save_peer_profile(repository, target, "C23印刷和记录媒介复制业", when)
    for index in range(1, 11):
        _save_peer_profile(repository, f"{index:06d}.SZ", "C23印刷和记录媒介复制业", when)

    result = TushareValuationEnrichmentService(
        repository, client=DailyBasicClient(_rows(target, count=10))
    ).enrich(target, as_of=when)

    assert result.snapshot is not None
    assert result.snapshot.industry_name == "C23印刷和记录媒介复制业"
    assert result.snapshot.pe_peer_count == result.snapshot.pb_peer_count == 10
    assert repository.get_industry_profile(target).industry_name == "包装印刷"
    assert repository.get_peer_industry_profile(target).industry_name == "C23印刷和记录媒介复制业"


def test_insufficient_tushare_peers_continue_to_a_real_universe_fallback(monkeypatch, tmp_path) -> None:
    import finscope.services.eastmoney_valuation_universe as eastmoney_valuation_universe

    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    when = datetime(2026, 7, 24)
    target = "600519.SH"
    _save_profile(repository, target, "白酒", when)
    for index in range(1, 11):
        _save_profile(repository, f"{index:06d}.SZ", "白酒", when)

    class WorkingUniverse:
        provider_name = "Eastmoney"
        valuation_method = "eastmoney_clist_exact_industry"
        valuation_endpoint = "clist_industry_percentile"

        def fetch_rows(self, *, as_of):
            assert as_of == when
            return _rows(target, count=10)

    monkeypatch.setattr(
        eastmoney_valuation_universe, "EastmoneyValuationUniverseProvider", WorkingUniverse,
    )
    status = ActionService(
        repository,
        Settings(database_path=tmp_path / "valuation.sqlite3", tushare_token="configured"),
    )._enrich_tushare_valuation(target, client=DailyBasicClient([]), as_of=when)

    assert status.availability is FactAvailability.AVAILABLE
    assert repository.get_valuation_snapshot(target).valuation_method == "eastmoney_clist_exact_industry"


def test_peer_evidence_reference_is_deterministic_and_contains_reproducible_peer_set(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    when = datetime(2026, 7, 24)
    target = "600519.SH"
    _save_profile(repository, target, "白酒", when)
    for index in range(1, 11):
        _save_profile(repository, f"{index:06d}.SZ", "白酒", when)

    first = TushareValuationEnrichmentService(
        repository, client=DailyBasicClient(_rows(target, count=10))
    ).enrich(target, as_of=when, checked_at=datetime(2026, 7, 25))
    second = TushareValuationEnrichmentService(
        repository, client=DailyBasicClient(_rows(target, count=10))
    ).enrich(target, as_of=when, checked_at=datetime(2026, 7, 26))

    assert first.source is not None and second.source is not None
    assert first.source.source_id == second.source.source_id
    assert first.source.excerpt == second.source.excerpt
    assert '"method":"tushare_daily_basic_exact_industry"' in first.source.excerpt
    assert '"ts_code":"000001.SZ"' in first.source.excerpt
    assert '"industry_source_id":"industry-000001.SZ"' in first.source.excerpt
    assert '"pe_ttm":20.0' in first.source.excerpt


def test_enrichment_resolves_weekend_request_to_latest_returned_tushare_trade_date(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    requested = datetime(2026, 7, 26)  # Sunday
    target = "600519.SH"
    _save_profile(repository, target, "白酒", requested)
    for index in range(1, 11):
        _save_profile(repository, f"{index:06d}.SZ", "白酒", requested)

    class WeekendClient(DailyBasicClient):
        def daily_basic(self, **kwargs):
            self.calls.append(kwargs)
            if "ts_code" in kwargs:
                return Frame([{"ts_code": target, "trade_date": "20260724", "pe_ttm": 20, "pb": 2}])
            assert kwargs["trade_date"] == "20260724"
            return Frame(_rows(target, count=10))

    client = WeekendClient([])
    result = TushareValuationEnrichmentService(repository, client=client).enrich(target, as_of=requested)

    assert result.snapshot is not None
    assert result.snapshot.as_of == datetime(2026, 7, 24)
    assert client.calls[0]["end_date"] == "20260726"


def test_repeated_enrichment_persists_identical_immutable_evidence_record(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    as_of = datetime(2026, 7, 24)
    target = "600519.SH"
    _save_profile(repository, target, "白酒", as_of)
    for index in range(1, 11):
        _save_profile(repository, f"{index:06d}.SZ", "白酒", as_of)
    service = ActionService(repository, Settings(database_path=tmp_path / "valuation.sqlite3", tushare_token="configured"))

    first = service._enrich_tushare_valuation(target, client=DailyBasicClient(_rows(target, count=10)), as_of=as_of)
    source_id = repository.get_valuation_snapshot(target).peer_evidence_source_id
    first_source = repository.get_sources([source_id])[0]
    second = service._enrich_tushare_valuation(target, client=DailyBasicClient(_rows(target, count=10)), as_of=as_of)
    second_source = repository.get_sources([source_id])[0]

    assert first.availability is second.availability is FactAvailability.AVAILABLE
    assert first_source == second_source
    assert first_source.published_at == as_of


def test_missing_or_non_positive_target_multiples_are_not_scored(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    when = datetime(2026, 7, 24)
    target = "600519.SH"
    _save_profile(repository, target, "白酒", when)
    for index in range(1, 11):
        _save_profile(repository, f"{index:06d}.SZ", "白酒", when)

    result = TushareValuationEnrichmentService(
        repository, client=DailyBasicClient(_rows(target, target_pe=0, target_pb=None, count=10))
    ).enrich(target, as_of=when)

    assert result.snapshot is None
    assert result.status.availability is FactAvailability.EMPTY


def test_repository_lists_only_source_verified_industry_profiles(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    when = datetime(2026, 7, 24)
    _save_profile(repository, "600519.SH", "白酒", when)
    source_id = "unverified-industry"
    repository.upsert_sources([SourceReference(source_id=source_id, source_type="financial", title="白酒", published_at=when)])
    repository.save_industry_profile(IndustryProfile(
        ts_code="000001.SZ", industry_name="白酒", industry_kind=IndustryKind.NON_FINANCIAL,
        source_id=source_id, updated_at=when, source_verified=False,
    ))

    assert [item.ts_code for item in repository.list_verified_industry_profiles()] == ["600519.SH"]


def test_manual_refresh_enrichment_persists_scoring_snapshot_and_audit_status(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    when = datetime(2026, 7, 24)
    target = "600519.SH"
    _save_profile(repository, target, "白酒", when)
    for index in range(1, 11):
        _save_profile(repository, f"{index:06d}.SZ", "白酒", when)

    result = ActionService(
        repository, Settings(database_path=tmp_path / "valuation.sqlite3", tushare_token="configured")
    )._enrich_tushare_valuation(target, client=DailyBasicClient(_rows(target, count=10)), as_of=when)

    assert result.availability is FactAvailability.AVAILABLE
    saved = repository.get_valuation_snapshot(target)
    assert saved is not None
    assert saved.industry_pe_percentile == 1.0
    statuses = repository.list_source_statuses(target)
    assert any(status.endpoint == "daily_basic_industry_percentile" and status.availability is FactAvailability.AVAILABLE for status in statuses)


def test_provider_failure_preserves_raw_snapshot_and_records_safe_status(monkeypatch, tmp_path) -> None:
    import finscope.services.eastmoney_valuation_universe as eastmoney_valuation_universe
    import finscope.services.sina_valuation_universe as sina_valuation_universe

    class UnavailableUniverse:
        def fetch_rows(self, *, as_of): raise RuntimeError("unavailable")

    monkeypatch.setattr(eastmoney_valuation_universe, "EastmoneyValuationUniverseProvider", UnavailableUniverse)
    monkeypatch.setattr(sina_valuation_universe, "SinaValuationUniverseProvider", UnavailableUniverse)
    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    when = datetime(2026, 7, 24)
    target = "600519.SH"
    _save_profile(repository, target, "白酒", when)
    repository.upsert_sources([
        SourceReference(source_id="raw-valuation", source_type="financial", title="原始估值", published_at=when)
    ])
    raw_snapshot = ValuationSnapshot(
        ts_code=target, as_of=when, source_ids=("raw-valuation",), pe_ttm=20, pb=2,
        industry_name="白酒",
    )
    repository.save_valuation_snapshot(raw_snapshot)

    status = ActionService(
        repository, Settings(database_path=tmp_path / "valuation.sqlite3", tushare_token="configured")
    )._enrich_tushare_valuation(target, client=FailingDailyBasicClient(), as_of=when)

    assert status.availability is FactAvailability.UNAVAILABLE
    assert status.error_code == "request_failed"
    assert repository.get_valuation_snapshot(target) == raw_snapshot


def test_market_refresh_runs_enrichment_after_persisting_market_facts(monkeypatch, tmp_path) -> None:
    """The explicit provider refresh, not a page load, persists peer percentiles."""

    import tushare
    import finscope.services.akshare_market_facts as akshare_market_facts
    import finscope.services.tushare_market_facts as tushare_market_facts
    from finscope.services.akshare_market_facts import EventFacts, MarketProfileFacts

    repository = SQLiteRepository(tmp_path / "valuation.sqlite3")
    when = datetime(2026, 7, 24)
    target = "600519.SH"
    assert repository.list_verified_industry_profiles() == []
    profile_source = SourceReference(
        source_id="target-profile", source_type="financial", title="目标行业与原始估值", published_at=when
    )
    target_industry = IndustryProfile(
        ts_code=target, industry_name="白酒", industry_kind=IndustryKind.NON_FINANCIAL,
        source_id=profile_source.source_id, updated_at=when,
    )
    raw_snapshot = ValuationSnapshot(
        ts_code=target, as_of=when, source_ids=(profile_source.source_id,), pe_ttm=20, pb=2,
        industry_name="白酒",
    )

    class AKShareProvider:
        def fetch_profile(self, _code):
            return MarketProfileFacts(None, None, (), ())
        def fetch_announcements(self, code):
            return EventFacts((), (), SourceStatus(
                ts_code=code, domain="event", provider="AKShare", endpoint="announcements",
                availability=FactAvailability.EMPTY, checked_at=when,
            ))
        def fetch_news(self, code):
            return EventFacts((), (), SourceStatus(
                ts_code=code, domain="event", provider="AKShare", endpoint="news",
                availability=FactAvailability.EMPTY, checked_at=when,
            ))

    class TushareProvider:
        def __init__(self, *, client):
            self.client = client
        def fetch_profile(self, _code):
            return MarketProfileFacts(
                target_industry, raw_snapshot, (profile_source,), (
                    SourceStatus(ts_code=target, domain="industry", provider="Tushare", endpoint="stock_basic", availability=FactAvailability.AVAILABLE, checked_at=when, as_of=when, source_ids=(profile_source.source_id,)),
                    SourceStatus(ts_code=target, domain="valuation", provider="Tushare", endpoint="daily_basic", availability=FactAvailability.AVAILABLE, checked_at=when, as_of=when, source_ids=(profile_source.source_id,)),
                ),
            )
        def fetch_announcements(self, code):
            return EventFacts((), (), SourceStatus(
                ts_code=code, domain="event", provider="Tushare", endpoint="anns",
                availability=FactAvailability.EMPTY, checked_at=when,
            ))

    class FullUniverseClient(DailyBasicClient):
        def stock_basic(self, **kwargs):
            assert kwargs == {"exchange": "", "list_status": "L", "fields": "ts_code,industry"}
            return Frame([
                {"ts_code": target, "industry": "白酒"},
                *[{"ts_code": f"{index:06d}.SZ", "industry": "白酒"} for index in range(1, 11)],
            ])

    monkeypatch.setattr(akshare_market_facts, "AKShareMarketFactsProvider", AKShareProvider)
    monkeypatch.setattr(tushare_market_facts, "TushareMarketFactsProvider", TushareProvider)
    monkeypatch.setattr(tushare, "pro_api", lambda _token: FullUniverseClient(_rows(target, count=10)))
    monkeypatch.setattr(ActionService, "_refresh_peer_industry_universe", lambda *_args, **_kwargs: 0)

    ActionService(
        repository, Settings(database_path=tmp_path / "valuation.sqlite3", tushare_token="configured")
    )._refresh_market_facts(target)

    assert repository.get_valuation_snapshot(target).industry_pe_percentile == 1.0
    assert any(
        status.endpoint == "daily_basic_industry_percentile" and status.availability is FactAvailability.AVAILABLE
        for status in repository.list_source_statuses(target)
    )
