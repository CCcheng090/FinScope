"""Explicit action boundary tests.

Every external or mutating workflow is deliberately exercised through POST;
the browser's GET-only views must never need these adapters.
"""

from __future__ import annotations

from finscope.services.actions import ActionOutcome
from finscope.services.actions import ActionService
from finscope.config import Settings


class SentinelActionService:
    """Proves route dispatch without constructing a provider or LLM client."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def run_cache_scan(self) -> ActionOutcome:
        self.calls.append("scan_sqlite_only")
        return ActionOutcome("cache_scan", "succeeded")

    def recompute_cache_scores(self) -> ActionOutcome:
        self.calls.append("recompute_sqlite_only")
        return ActionOutcome("cache_recompute", "succeeded")

    def refresh_stock(self, _ts_code: str) -> ActionOutcome:
        self.calls.append("provider_refresh_only")
        return ActionOutcome("refresh", "succeeded")

    def generate_research(self, _ts_code: str) -> ActionOutcome:
        self.calls.append("llm_research_only")
        return ActionOutcome("research", "succeeded")


def test_manual_cache_scan_is_an_explicit_post_and_uses_safe_outcome(api_client) -> None:
    response = api_client.post("/api/v1/scans/cache")

    assert response.status_code == 200
    assert response.json()["data"]["operation"] == "cache_scan"
    assert response.json()["error"] is None


def test_cache_recalculation_is_an_explicit_post(api_client) -> None:
    response = api_client.post("/api/v1/scans/cache/recompute")

    assert response.status_code == 200
    assert response.json()["data"]["operation"] == "cache_recompute"


def test_csi300_cache_scan_endpoint_has_been_removed(api_client) -> None:
    response = api_client.post("/api/v1/scans/csi300/cache")

    assert response.status_code == 404


def test_successful_research_persists_an_unread_completion_notification(monkeypatch, tmp_path) -> None:
    """A background completion must survive even when the initiating page is gone."""

    from types import SimpleNamespace
    from finscope.watchlist import WatchlistEntry

    class Context:
        event = object()
        sources = ()
        def boundary(self): return object()

    class Workflow:
        def invoke(self, *_args, **_kwargs): return object()

    class Repository:
        def __init__(self): self.notifications = []
        def get_watchlist_entry(self, _code): return WatchlistEntry(ts_code="600519.SH", name="贵州茅台")
        def list_latest_scorecards(self): return [SimpleNamespace(ts_code="600519.SH", as_of=1)]
        def get_daily_bars(self, _code): return []
        def save_scorecard_research_run(self, *_args, **_kwargs): return "research-run-1"
        def add_notification(self, **kwargs):
            self.notifications.append(kwargs)
            return SimpleNamespace(notification_id="notice-research-run-1")

    import finscope.services.scorecard_research as scorecard_research
    monkeypatch.setattr(scorecard_research, "build_scorecard_research_context", lambda *_args, **_kwargs: Context())
    repository = Repository()
    service = ActionService(
        repository,
        Settings(database_path=tmp_path / "unused.sqlite3", llm_api_key="test-key", llm_enabled=True),
        workflow_factory=Workflow,
    )

    outcome = service.generate_research("600519.SH")

    assert outcome.status == "succeeded"
    assert outcome.details == {"run_id": "research-run-1", "notification_id": "notice-research-run-1"}
    assert repository.notifications == [{
        "ts_code": "600519.SH", "category": "research", "title": "深度研究简报已成功生成",
        "body": "贵州茅台（600519.SH）的结构化研究简报已归档，可在研究简报中查看。",
        "dedupe_key": "research-complete:research-run-1",
    }]


def test_generate_research_collects_money_flow_only_for_explicit_action(monkeypatch, tmp_path) -> None:
    """The research POST may fetch money flow; normal cache reads never may."""

    from datetime import datetime
    from types import SimpleNamespace

    from finscope.data import DailyBar
    from finscope.services.technical_research_facts import MoneyFlowCollection
    from finscope.watchlist import WatchlistEntry
    import finscope.services.scorecard_research as scorecard_research

    class FlowCollector:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def __call__(self, ts_code: str, *, checked_at: datetime) -> MoneyFlowCollection:
            self.calls.append(ts_code)
            return MoneyFlowCollection.uncovered(ts_code, checked_at, "资金流来源不可用")

    class Context:
        event = object()
        sources = ()
        def boundary(self): return object()

    class Workflow:
        def invoke(self, *_args, **_kwargs): return object()

    class Repository:
        def get_watchlist_entry(self, _code): return WatchlistEntry(ts_code="600519.SH", name="贵州茅台")
        def list_latest_scorecards(self): return [SimpleNamespace(ts_code="600519.SH", as_of=1)]
        def get_daily_bars(self, _code):
            return [DailyBar(
                ts_code="600519.SH", traded_at=datetime(2026, 7, 28),
                open=1, high=1, low=1, close=1, volume=100, source_id="daily-1",
            )]
        def save_scorecard_research_run(self, *_args, **_kwargs): return "research-run-1"
        def add_notification(self, **_kwargs): return SimpleNamespace(notification_id="notice-1")

    captured: dict[str, object] = {}
    def build_context(*_args, **kwargs):
        captured["technical_evidence"] = kwargs.get("technical_evidence")
        return Context()
    monkeypatch.setattr(scorecard_research, "build_scorecard_research_context", build_context)
    collector = FlowCollector()
    service = ActionService(
        Repository(), Settings(database_path=tmp_path / "unused.sqlite3", llm_api_key="test-key", llm_enabled=True),
        workflow_factory=Workflow, money_flow_collector=collector,
    )

    outcome = service.generate_research("600519.SH")

    assert outcome.status == "succeeded"
    assert collector.calls == ["600519.SH"]
    evidence = captured["technical_evidence"]
    assert evidence is not None
    assert "资金流来源不可用" in evidence.all_data_gaps


def test_generate_research_marks_stale_injected_money_flow_uncovered(monkeypatch, tmp_path) -> None:
    """Dependency injection cannot bypass the same five-day freshness boundary."""

    from datetime import datetime, timedelta
    from types import SimpleNamespace
    from finscope.data import DailyBar
    from finscope.services.technical_research_facts import MoneyFlowCollection
    from finscope.watchlist import WatchlistEntry
    import finscope.services.scorecard_research as scorecard_research

    as_of = datetime(2026, 7, 28)
    class Context:
        event = object(); sources = ()
        def boundary(self): return object()
    class Workflow:
        def invoke(self, *_args, **_kwargs): return object()
    class Repository:
        def get_watchlist_entry(self, _code): return WatchlistEntry(ts_code="600519.SH", name="贵州茅台")
        def list_latest_scorecards(self): return [SimpleNamespace(ts_code="600519.SH", as_of=1)]
        def get_daily_bars(self, _code): return [DailyBar(ts_code="600519.SH", traded_at=as_of, open=1, high=1, low=1, close=1, volume=1, source_id="daily-1")]
        def get_sources(self, _ids): return []
        def save_scorecard_research_run(self, *_args, **_kwargs): return "run"
        def add_notification(self, **_kwargs): return SimpleNamespace(notification_id="notice")
    captured = {}
    def build_context(*_args, **kwargs):
        captured["evidence"] = kwargs["technical_evidence"]
        return Context()
    monkeypatch.setattr(scorecard_research, "build_scorecard_research_context", build_context)
    def stale_collector(ts_code, *, checked_at):
        return MoneyFlowCollection.available(ts_code=ts_code, provider="fixture", endpoint="fixture", as_of=as_of - timedelta(days=6), checked_at=checked_at, unit="元", main_net_inflow=1, field_semantics="fixture")
    service = ActionService(Repository(), Settings(database_path=tmp_path / "unused.sqlite3", llm_api_key="key", llm_enabled=True), workflow_factory=Workflow, money_flow_collector=stale_collector)

    outcome = service.generate_research("600519.SH")

    assert outcome.status == "succeeded"
    assert captured["evidence"].snapshot.money_flow.coverage == "未覆盖"
    assert "时效" in captured["evidence"].snapshot.money_flow.data_gap


def test_generate_research_marks_future_injected_money_flow_uncovered(monkeypatch, tmp_path) -> None:
    from datetime import datetime, timedelta
    from types import SimpleNamespace
    from finscope.data import DailyBar
    from finscope.services.technical_research_facts import MoneyFlowCollection
    from finscope.watchlist import WatchlistEntry
    import finscope.services.scorecard_research as scorecard_research

    as_of = datetime(2026, 7, 28)
    class Context:
        event = object(); sources = ()
        def boundary(self): return object()
    class Workflow:
        def invoke(self, *_args, **_kwargs): return object()
    class Repository:
        def get_watchlist_entry(self, _code): return WatchlistEntry(ts_code="600519.SH", name="贵州茅台")
        def list_latest_scorecards(self): return [SimpleNamespace(ts_code="600519.SH", as_of=1)]
        def get_daily_bars(self, _code): return [DailyBar(ts_code="600519.SH", traded_at=as_of, open=1, high=1, low=1, close=1, volume=1, source_id="daily-1")]
        def get_sources(self, _ids): return []
        def save_scorecard_research_run(self, *_args, **_kwargs): return "run"
        def add_notification(self, **_kwargs): return SimpleNamespace(notification_id="notice")
    captured = {}
    monkeypatch.setattr(scorecard_research, "build_scorecard_research_context", lambda *_args, **kwargs: (captured.update(evidence=kwargs["technical_evidence"]) or Context()))
    def future_collector(ts_code, *, checked_at):
        return MoneyFlowCollection.available(ts_code=ts_code, provider="fixture", endpoint="fixture", as_of=as_of + timedelta(days=1), checked_at=checked_at, unit="元", main_net_inflow=1, field_semantics="fixture")
    service = ActionService(Repository(), Settings(database_path=tmp_path / "unused.sqlite3", llm_api_key="key", llm_enabled=True), workflow_factory=Workflow, money_flow_collector=future_collector)

    assert service.generate_research("600519.SH").status == "succeeded"
    assert captured["evidence"].snapshot.money_flow.coverage == "未覆盖"
    assert "晚于缓存日线" in captured["evidence"].snapshot.money_flow.data_gap


def test_technical_agent_instruction_demands_numeric_indicators_and_gap_disclosure() -> None:
    from finscope.agents.llm_nodes import ROLE_INSTRUCTIONS

    prompt = ROLE_INSTRUCTIONS["technical_analyst"]

    for required in ("MA5", "MACD", "成交量", "资金流未覆盖", "不得编造资金流"):
        assert required in prompt


def test_refresh_and_research_reject_invalid_stock_codes_without_running_workflows(api_client) -> None:
    refresh = api_client.post("/api/v1/stocks/not-a-code/refresh")
    research = api_client.post("/api/v1/stocks/not-a-code/research-runs")

    assert refresh.status_code == research.status_code == 422
    assert refresh.json()["error"]["code"] == "request_rejected"
    assert research.json()["error"]["code"] == "request_rejected"


def test_successful_stock_refresh_recalculates_its_cached_scorecard_without_another_provider_call(monkeypatch, tmp_path) -> None:
    """A refresh must not leave a stale provider failure in the displayed scorecard."""

    from finscope.watchlist import WatchlistEntry

    class Repository:
        def get_watchlist_entry(self, _code):
            return WatchlistEntry(ts_code="002354.SZ", name="天娱数科")

    service = ActionService(
        Repository(), Settings(database_path=tmp_path / "unused.sqlite3", tushare_token="configured"),
    )
    monkeypatch.setattr(service, "_refresh_daily", lambda *_args: {"status": "succeeded"})
    monkeypatch.setattr(service, "_refresh_financial", lambda *_args: {"status": "succeeded"})
    monkeypatch.setattr(service, "_refresh_market_facts", lambda *_args, **_kwargs: {"events_written": 0})
    monkeypatch.setattr(service, "_refresh_soft_risk_facts", lambda *_args: {"soft_risk_source_status_count": 3})
    recalculated: list[str] = []
    monkeypatch.setattr(service, "_recalculate_refreshed_scorecard", lambda entry: recalculated.append(entry.ts_code))

    outcome = service.refresh_stock("002354.SZ")

    assert outcome.status == "succeeded"
    assert recalculated == ["002354.SZ"]


def test_csi300_refresh_helper_accepts_a_verified_constituent_without_watchlist_membership(monkeypatch, tmp_path) -> None:
    """The CSI 300 worker must not be constrained by the user's self-selected pool."""

    from types import SimpleNamespace

    class Repository:
        def list_source_statuses(self, _code):
            return [
                SimpleNamespace(domain=SimpleNamespace(value=domain), availability=SimpleNamespace(value="available"))
                for domain in ("industry", "valuation", "hard_risk")
            ]

    service = ActionService(
        Repository(), Settings(database_path=tmp_path / "unused.sqlite3", tushare_token="configured"),
    )
    monkeypatch.setattr(service, "_refresh_daily", lambda *_args: {"status": "succeeded"})
    monkeypatch.setattr(service, "_refresh_financial", lambda *_args: {"cache_state": "refreshed"})
    monkeypatch.setattr(service, "_refresh_market_facts", lambda *_args, **_kwargs: {})
    monkeypatch.setattr(service, "_refresh_soft_risk_facts", lambda *_args: {})
    recalculated: list[tuple[str, str]] = []
    monkeypatch.setattr(
        service, "_recalculate_refreshed_scorecard",
        lambda entry: recalculated.append((entry.ts_code, entry.name)),
    )

    result = service.refresh_csi300_constituent("600519.SH", "贵州茅台")

    assert result.status == "succeeded"
    assert result.scorecard_recalculated is True
    assert result.domain_states == {
        "daily": "succeeded", "financial": "succeeded", "industry": "available",
        "valuation": "available", "risk": "available",
    }
    assert recalculated == [("600519.SH", "贵州茅台")]


def test_daily_refresh_requests_enough_real_history_for_ema169(monkeypatch, tmp_path) -> None:
    """Long indicators need a real warm-up window; the browser must not seed them."""

    from datetime import date, timedelta
    from types import SimpleNamespace
    import finscope.data as data_module
    import finscope.services.sync as sync_module

    captured: dict[str, object] = {}

    class Provider:
        def __init__(self, **kwargs):
            captured.setdefault("provider_start_dates", []).append(kwargs["start_date"])

    class Fallback:
        def __init__(self, *_providers):
            pass

    class Sync:
        def __init__(self, *_args):
            pass

        def sync(self, _codes, **kwargs):
            captured["sync_start_date"] = kwargs["start_date"]
            return SimpleNamespace(run=SimpleNamespace(status="succeeded", error_code=None), bars_written=500)

    monkeypatch.setattr(data_module, "TushareProvider", Provider)
    monkeypatch.setattr(data_module, "AKShareProvider", Provider)
    monkeypatch.setattr(data_module, "FallbackMarketProvider", Fallback)
    monkeypatch.setattr(sync_module, "SyncService", Sync)
    service = ActionService(object(), Settings(database_path=tmp_path / "unused.sqlite3", tushare_token="configured"))

    outcome = service._refresh_daily("002156.SZ", "通富微电")

    assert outcome["status"] == "succeeded"
    assert date.today() - captured["sync_start_date"] == timedelta(days=760)
    assert captured["provider_start_dates"] == [captured["sync_start_date"], captured["sync_start_date"]]


def test_gets_do_not_dispatch_actions_and_each_explicit_post_uses_only_its_adapter(api_client) -> None:
    sentinel = SentinelActionService()
    api_client.app.state.action_service = sentinel

    for path in ("/api/v1/overview", "/api/v1/stocks", "/api/v1/notifications", "/api/v1/operations/health"):
        assert api_client.get(path).status_code == 200
    assert sentinel.calls == []

    assert api_client.post("/api/v1/scans/cache").status_code == 200
    assert api_client.post("/api/v1/scans/cache/recompute").status_code == 200
    assert api_client.post("/api/v1/scans/csi300/cache").status_code == 404
    assert api_client.post("/api/v1/stocks/600519.SH/refresh").status_code == 200
    assert api_client.post("/api/v1/stocks/600519.SH/research-runs").status_code == 200
    assert sentinel.calls == ["scan_sqlite_only", "recompute_sqlite_only", "provider_refresh_only", "llm_research_only"]


def test_market_refresh_reuses_existing_hard_risk_contract(monkeypatch, tmp_path) -> None:
    """The action adapter must preserve the deterministic P1 hard-risk contract."""

    import finscope.services.akshare_market_facts as market_facts

    class Facts:
        sources = ()
        statuses = ()
        industry = None
        valuation = None

    class Events:
        sources = ()
        status = object()
        events = ()

    class Provider:
        def fetch_profile(self, _code): return Facts()
        def fetch_announcements(self, _code): return Events()
        def fetch_news(self, _code): return Events()

    class Repository:
        def upsert_sources(self, _sources): pass
        def save_source_status(self, _status): pass
        def save_industry_profile(self, _profile): pass
        def save_valuation_snapshot(self, _valuation): pass
        def upsert_verified_events(self, _events): return 0
        def save_risk_snapshot(self, _snapshot): pass

    monkeypatch.setattr(market_facts, "AKShareMarketFactsProvider", Provider)
    service = ActionService(Repository(), Settings(database_path=tmp_path / "unused.sqlite3"))

    assert service._refresh_market_facts("600519.SH")["events_written"] == 0


def test_peer_industry_refresh_persists_a_full_baostock_directory(monkeypatch, tmp_path) -> None:
    from datetime import datetime

    from finscope.models import SourceReference
    from finscope.research import FactAvailability, FactDomain, IndustryKind, IndustryProfile, SourceStatus
    from finscope.services.akshare_market_facts import MarketProfileFacts
    import finscope.services.baostock_market_facts as baostock_market_facts

    now = datetime(2026, 7, 27, 10, 0)
    source = SourceReference(source_id="peer-industry-1", source_type="financial", title="行业目录", published_at=now)
    facts = MarketProfileFacts(
        IndustryProfile(ts_code="002156.SZ", industry_name="C39电子设备制造业", industry_kind=IndustryKind.NON_FINANCIAL, source_id=source.source_id, updated_at=now),
        None,
        (source,),
        (SourceStatus(ts_code="002156.SZ", domain=FactDomain.INDUSTRY, provider="Baostock", endpoint="query_stock_industry_peer_universe", availability=FactAvailability.AVAILABLE, checked_at=now, as_of=now, source_ids=(source.source_id,)),),
    )

    class Provider:
        def fetch_all_industries(self, *, checked_at): return {"002156.SZ": facts}

    class Repository:
        def __init__(self): self.sources = []; self.profiles = []; self.statuses = []
        def list_verified_industry_profiles(self): return []
        def upsert_sources(self, items): self.sources.extend(items)
        def save_industry_profile(self, profile): self.profiles.append(profile)
        def save_source_status(self, status): self.statuses.append(status)

    monkeypatch.setattr(baostock_market_facts, "BaostockMarketFactsProvider", Provider)
    repository = Repository()
    service = ActionService(repository, Settings(database_path=tmp_path / "unused.sqlite3", tushare_token="configured"))

    assert service._refresh_peer_industry_universe(checked_at=now) == 1
    assert repository.sources == [source]
    assert repository.profiles == [facts.industry]
    assert repository.statuses == list(facts.statuses)


def test_peer_valuation_uses_the_latest_cached_daily_trade_date_as_its_cutoff(tmp_path) -> None:
    from datetime import datetime

    from finscope.data import DailyBar, Security
    from finscope.models import SourceReference
    from finscope.storage import SQLiteRepository

    repository = SQLiteRepository(tmp_path / "valuation-cutoff.sqlite3")
    repository.upsert_securities([Security(ts_code="002156.SZ", name="通富微电")])
    repository.upsert_sources([SourceReference(source_id="daily-source", source_type="market", title="日线", published_at=datetime(2026, 7, 24))])
    repository.upsert_daily_bars([DailyBar(ts_code="002156.SZ", traded_at=datetime(2026, 7, 24), open=1, high=2, low=1, close=2, volume=100, source_id="daily-source")])

    service = ActionService(repository, Settings(database_path=tmp_path / "valuation-cutoff.sqlite3"))

    assert service._peer_valuation_cutoff("002156.SZ", fallback=datetime(2026, 7, 27)) == datetime(2026, 7, 24)


def test_market_refresh_backfills_only_verified_announcement_cninfo_links(monkeypatch, tmp_path) -> None:
    """CNINFO is consulted only for announcement sources during manual refresh."""

    from datetime import datetime
    from types import SimpleNamespace

    from finscope.models import SourceReference
    from finscope.research import FactAvailability, FactDomain, SourceStatus, VerifiedEvent
    from finscope.watchlist import WatchlistEntry
    import finscope.services.akshare_market_facts as market_facts
    import finscope.services.cninfo_links as cninfo_links
    import finscope.services.tencent_market_facts as tencent_market_facts

    now = datetime(2026, 7, 27, 10, 0)
    announcement_source = SourceReference(
        source_id="announcement-1", source_type="announcement", title="半年度报告", published_at=now,
    )
    news_source = SourceReference(
        source_id="news-1", source_type="news", title="公司新闻", published_at=now,
    )
    announcement_status = SourceStatus(
        ts_code="002354.SZ", domain=FactDomain.EVENT, provider="fixture", endpoint="events",
        availability=FactAvailability.AVAILABLE, checked_at=now, source_ids=("announcement-1",),
    )
    news_status = SourceStatus(
        ts_code="002354.SZ", domain=FactDomain.EVENT, provider="fixture", endpoint="news",
        availability=FactAvailability.AVAILABLE, checked_at=now, source_ids=("news-1",),
    )

    class ProfileFacts:
        sources = ()
        statuses = ()
        industry = None
        valuation = None

    class AnnouncementFacts:
        sources = (announcement_source,)
        events = (VerifiedEvent(
            event_id="announcement-event", ts_code="002354.SZ", kind="company_announcement",
            title="天娱数科：2026年半年度报告", occurred_at=now, source_id="announcement-1",
        ),)
        status = announcement_status

    class NewsFacts:
        sources = (news_source,)
        events = (VerifiedEvent(
            event_id="news-event", ts_code="002354.SZ", kind="company_news",
            title="天娱数科新闻", occurred_at=now, source_id="news-1",
        ),)
        status = news_status

    class Provider:
        def fetch_profile(self, _code): return ProfileFacts()
        def fetch_announcements(self, _code): return AnnouncementFacts()
        def fetch_news(self, _code): return NewsFacts()

    class Repository:
        def __init__(self): self.updated_urls = []; self.events = []
        def get_watchlist_entry(self, _code): return WatchlistEntry(ts_code="002354.SZ", name="天娱数科")
        def upsert_sources(self, _sources): pass
        def update_source_url(self, source_id, url): self.updated_urls.append((source_id, url)); return True
        def save_source_status(self, _status): pass
        def save_industry_profile(self, _profile): pass
        def save_valuation_snapshot(self, _valuation): pass
        def upsert_verified_events(self, events): self.events.extend(events); return len(events)
        def save_risk_snapshot(self, _snapshot): pass

    monkeypatch.setattr(market_facts, "AKShareMarketFactsProvider", Provider)
    monkeypatch.setattr(
        tencent_market_facts.TencentMarketFactsProvider,
        "fetch_security_name",
        lambda *_args, **_kwargs: SimpleNamespace(security_name=None, sources=(), status=None),
    )
    monkeypatch.setattr(
        tencent_market_facts.TencentMarketFactsProvider,
        "fetch_valuation",
        lambda *_args, **_kwargs: SimpleNamespace(valuation=None, sources=(), statuses=()),
    )
    matcher_calls = []
    def _verified_url(*args):
        matcher_calls.append(args)
        return "https://static.cninfo.com.cn/finalpage/2026-07-27/verified.PDF"
    monkeypatch.setattr(cninfo_links, "unique_cninfo_url", _verified_url)
    repository = Repository()
    service = ActionService(repository, Settings(database_path=tmp_path / "unused.sqlite3"))

    result = service._refresh_market_facts("002354.SZ", watchlist_name="天娱数科")

    assert matcher_calls == [("002354.SZ", "天娱数科", now, "天娱数科：2026年半年度报告")]
    assert repository.updated_urls == [("announcement-1", "https://static.cninfo.com.cn/finalpage/2026-07-27/verified.PDF")]
    assert result["cninfo_links_updated"] == 1


def test_market_refresh_uses_tushare_profile_when_akshare_profile_is_unavailable(monkeypatch, tmp_path) -> None:
    from datetime import datetime

    from finscope.research import FactAvailability, FactDomain, IndustryKind, IndustryProfile, SourceStatus, VerifiedEvent

    import finscope.services.akshare_market_facts as market_facts
    import finscope.services.tushare_market_facts as tushare_market_facts

    now = datetime(2026, 7, 26)

    class Facts:
        sources = ()
        statuses = (
            SourceStatus(ts_code="600519.SH", domain=FactDomain.INDUSTRY, provider="AKShare", endpoint="profile", availability=FactAvailability.UNAVAILABLE, checked_at=now, error_code="request_failed"),
            SourceStatus(ts_code="600519.SH", domain=FactDomain.VALUATION, provider="AKShare", endpoint="profile", availability=FactAvailability.UNAVAILABLE, checked_at=now, error_code="request_failed"),
        )
        industry = None
        valuation = None

    class TushareFacts:
        sources = ()
        statuses = (
            SourceStatus(ts_code="600519.SH", domain=FactDomain.INDUSTRY, provider="Tushare", endpoint="stock_basic", availability=FactAvailability.AVAILABLE, checked_at=now, as_of=now, source_ids=("industry-source",)),
        )
        industry = IndustryProfile(ts_code="600519.SH", industry_name="白酒", industry_kind=IndustryKind.NON_FINANCIAL, source_id="industry-source", updated_at=now)
        valuation = None

    class Events:
        sources = ()
        status = SourceStatus(ts_code="600519.SH", domain=FactDomain.EVENT, provider="AKShare", endpoint="news", availability=FactAvailability.EMPTY, checked_at=now)
        events = ()

    class TushareEvents:
        sources = ()
        status = SourceStatus(ts_code="600519.SH", domain=FactDomain.EVENT, provider="Tushare", endpoint="anns", availability=FactAvailability.AVAILABLE, checked_at=now, as_of=now, source_ids=("announcement-source",))
        events = (VerifiedEvent(event_id="announcement-1", ts_code="600519.SH", kind="official_announcement", title="公告", occurred_at=now, source_id="announcement-source"),)

    class AKShareProvider:
        def fetch_profile(self, _code): return Facts()
        def fetch_announcements(self, _code): return Events()
        def fetch_news(self, _code): return Events()

    class TushareProvider:
        def __init__(self, *, client): self.client = client
        def fetch_profile(self, _code): return TushareFacts()
        def fetch_announcements(self, _code): return TushareEvents()

    class Repository:
        def __init__(self): self.industries, self.events = [], []
        def upsert_sources(self, _sources): pass
        def save_source_status(self, _status): pass
        def save_industry_profile(self, profile): self.industries.append(profile)
        def save_valuation_snapshot(self, _valuation): pass
        def upsert_verified_events(self, events): self.events.extend(events); return len(events)
        def save_risk_snapshot(self, _snapshot): pass

    monkeypatch.setattr(market_facts, "AKShareMarketFactsProvider", AKShareProvider)
    monkeypatch.setattr(tushare_market_facts, "TushareMarketFactsProvider", TushareProvider)
    import tushare
    monkeypatch.setattr(tushare, "pro_api", lambda _token: object())
    repository = Repository()
    service = ActionService(repository, Settings(database_path=tmp_path / "unused.sqlite3", tushare_token="configured"))

    service._refresh_market_facts("600519.SH")

    assert repository.industries == [TushareFacts.industry]
    assert repository.events == [TushareEvents.events[0]]


def test_market_refresh_uses_only_tushare_name_fact_for_st_risk_scope(monkeypatch, tmp_path) -> None:
    """A watchlist label must not prove ST absence; the provider fact may."""

    from datetime import datetime
    from types import SimpleNamespace

    from finscope.models import SourceReference
    from finscope.research import (
        FactAvailability, FactDomain, IndustryKind, IndustryProfile,
        RiskCheckStatus, SourceStatus,
    )
    from finscope.research.risk_checks import (
        EARNINGS_WARNING, MAJOR_NEGATIVE_ANNOUNCEMENT, ST_DELISTING,
        VerifiedSecurityName,
    )
    from finscope.services.tushare_market_facts import SecurityNameFacts

    import finscope.services.akshare_market_facts as market_facts
    import finscope.services.tushare_market_facts as tushare_market_facts

    now = datetime(2026, 7, 26, 10, 0)
    name_source = SourceReference(
        source_id="tushare-name-1", source_type="market",
        title="Tushare 证券名称", published_at=now,
    )
    hard_risk_status = SourceStatus(
        ts_code="600519.SH", domain=FactDomain.HARD_RISK, provider="Tushare",
        endpoint="stock_basic_name", availability=FactAvailability.AVAILABLE,
        checked_at=now, as_of=now, source_ids=(name_source.source_id,),
    )

    class ProfileFacts:
        sources = ()
        statuses = ()
        industry = IndustryProfile(
            ts_code="600519.SH", industry_name="白酒", industry_kind=IndustryKind.NON_FINANCIAL,
            source_id="profile-source", updated_at=now,
        )
        valuation = SimpleNamespace(as_of=now)

    class EmptyEvents:
        sources = ()
        events = ()
        status = SimpleNamespace(availability=SimpleNamespace(value="available"))

    class AKShareProvider:
        def fetch_profile(self, _code): return ProfileFacts()
        def fetch_announcements(self, _code): return EmptyEvents()
        def fetch_news(self, _code): return EmptyEvents()

    class TushareProvider:
        def __init__(self, *, client): self.client = client
        def fetch_security_name(self, _code):
            return SecurityNameFacts(
                VerifiedSecurityName(name="贵州茅台", as_of=now, source_id=name_source.source_id),
                (name_source,), hard_risk_status,
            )

    class Repository:
        def __init__(self): self.sources, self.statuses, self.snapshots = [], [], []
        def upsert_sources(self, items): self.sources.extend(items)
        def save_source_status(self, status): self.statuses.append(status)
        def save_industry_profile(self, _profile): pass
        def save_valuation_snapshot(self, _valuation): pass
        def upsert_verified_events(self, _events): return 0
        def save_risk_snapshot(self, snapshot): self.snapshots.append(snapshot)

    monkeypatch.setattr(market_facts, "AKShareMarketFactsProvider", AKShareProvider)
    monkeypatch.setattr(tushare_market_facts, "TushareMarketFactsProvider", TushareProvider)
    import tushare
    monkeypatch.setattr(tushare, "pro_api", lambda _token: object())
    repository = Repository()
    service = ActionService(
        repository, Settings(database_path=tmp_path / "unused.sqlite3", tushare_token="configured"),
    )
    monkeypatch.setattr(
        service, "_prepare_tushare_peer_industries",
        lambda *_args, **_kwargs: SimpleNamespace(availability=FactAvailability.UNAVAILABLE),
    )

    service._refresh_market_facts("600519.SH")

    snapshot = repository.snapshots[0]
    checks = {item.risk_type: item for item in snapshot.checks}
    assert checks[ST_DELISTING].status is RiskCheckStatus.VERIFIED_ABSENT
    assert checks[ST_DELISTING].source_ids == (name_source.source_id,)
    assert checks[EARNINGS_WARNING].status is RiskCheckStatus.NOT_COVERED
    assert checks[MAJOR_NEGATIVE_ANNOUNCEMENT].status is RiskCheckStatus.NOT_COVERED
    assert name_source in repository.sources
    assert hard_risk_status in repository.statuses


def test_soft_risk_refresh_persists_only_coverage_sources_and_statuses(monkeypatch, tmp_path) -> None:
    from datetime import datetime
    from types import SimpleNamespace

    from finscope.models import SourceReference
    from finscope.research import FactAvailability, FactDomain, SourceStatus
    import finscope.services.soft_risk_facts as soft_risk_facts

    now = datetime(2026, 7, 27, 15, 0)
    source = SourceReference(
        source_id="soft-risk-source", source_type="announcement",
        title="股权质押核查", published_at=now,
    )
    status = SourceStatus(
        ts_code="002354.SZ", domain=FactDomain.EVENT, provider="AKShare",
        endpoint="individual_pledge", availability=FactAvailability.AVAILABLE,
        checked_at=now, as_of=now, source_ids=(source.source_id,),
    )

    class Provider:
        def __init__(self, **_kwargs): pass
        def fetch(self, ts_code):
            assert ts_code == "002354.SZ"
            return SimpleNamespace(sources=(source,), statuses=(status,))

    class Repository:
        def __init__(self): self.sources, self.statuses = [], []
        def upsert_sources(self, values): self.sources.extend(values)
        def save_source_status(self, value): self.statuses.append(value)

    monkeypatch.setattr(soft_risk_facts, "SoftRiskFactsProvider", Provider)
    import tushare
    monkeypatch.setattr(tushare, "pro_api", lambda _token: object())
    repository = Repository()
    service = ActionService(
        repository, Settings(database_path=tmp_path / "unused.sqlite3", tushare_token="configured"),
    )

    result = service._refresh_soft_risk_facts("002354.SZ")

    assert result == {"soft_risk_source_status_count": 1}
    assert repository.sources == [source]
    assert repository.statuses == [status]
