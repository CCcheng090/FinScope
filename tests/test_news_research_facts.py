from datetime import datetime

from finscope.models import SourceReference
from finscope.research import FactAvailability, FactDomain, SourceStatus, VerifiedEvent
from finscope.services.news_research_facts import build_news_research_evidence


NOW = datetime(2026, 7, 28, 9, 0)
CODE = "000001.SZ"


def _source(source_id: str, source_type: str = "news") -> SourceReference:
    return SourceReference(
        source_id=source_id, source_type=source_type, title=f"来源 {source_id}",
        published_at=NOW, url="https://example.com/article", excerpt="已缓存的事件摘要",
    )


def _event(kind: str, source_id: str, *, ts_code: str = CODE) -> VerifiedEvent:
    return VerifiedEvent(
        event_id=f"event-{kind}", ts_code=ts_code, kind=kind, title=f"{kind} 标题",
        occurred_at=NOW, source_id=source_id,
    )


def _available_status(endpoint: str, source_id: str) -> SourceStatus:
    return SourceStatus(
        ts_code=CODE, domain=FactDomain.EVENT, provider="cached", endpoint=endpoint,
        availability=FactAvailability.AVAILABLE, checked_at=NOW, as_of=NOW, source_ids=(source_id,),
    )


def test_news_snapshot_preserves_cached_events_and_source_classes() -> None:
    announcement, forecast, news = _source("announcement-1", "announcement"), _source("forecast-1", "announcement"), _source("news-1")
    evidence = build_news_research_evidence(
        ts_code=CODE,
        events=(
            _event("company_announcement", announcement.source_id),
            _event("performance_forecast", forecast.source_id),
            _event("company_news", news.source_id),
        ),
        sources=(announcement, forecast, news),
        statuses=(
            _available_status("announcements", announcement.source_id),
            _available_status("performance_forecasts", forecast.source_id),
            _available_status("company_news", news.source_id),
        ),
        as_of=NOW,
    )
    assert evidence.snapshot.counts.announcements == 1
    assert evidence.snapshot.counts.performance_forecasts == 1
    assert evidence.snapshot.counts.news == 1
    assert evidence.snapshot.coverage.announcements.state == "可用"
    assert evidence.snapshot.timeline[0].source_id == "announcement-1"
    assert evidence.raw_sources[0].url is not None


def test_missing_event_scope_is_not_presented_as_no_negative_news() -> None:
    unavailable = SourceStatus(
        ts_code=CODE, domain=FactDomain.EVENT, provider="cached", endpoint="announcements",
        availability=FactAvailability.UNAVAILABLE, checked_at=NOW,
    )
    evidence = build_news_research_evidence(
        ts_code=CODE, events=(), sources=(), statuses=(unavailable,), as_of=NOW,
    )
    assert evidence.snapshot.coverage.announcements.state == "来源不可用"
    assert "公告来源不可用" in evidence.data_gaps
    assert "无负面公告" not in evidence.source.excerpt


def test_news_packet_filters_other_stocks_and_discloses_missing_sources() -> None:
    source = _source("own-news")
    evidence = build_news_research_evidence(
        ts_code=CODE,
        events=(_event("company_news", source.source_id), _event("company_news", "other-news", ts_code="000002.SZ")),
        sources=(source,), statuses=(), as_of=NOW,
    )
    assert [item.source_id for item in evidence.snapshot.timeline] == ["own-news"]
    assert "新闻事件来源不可解析：other-news" not in evidence.data_gaps
    assert evidence.snapshot.coverage.announcements.state == "未覆盖"


def test_stale_event_cache_is_not_presented_as_available() -> None:
    old = datetime(2026, 5, 1, 9, 0)
    source = SourceReference(source_id="old-news", source_type="news", title="旧新闻", published_at=old, excerpt="旧缓存")
    status = SourceStatus(
        ts_code=CODE, domain=FactDomain.EVENT, provider="cached", endpoint="company_news",
        availability=FactAvailability.AVAILABLE, checked_at=old, as_of=old, source_ids=(source.source_id,),
    )
    evidence = build_news_research_evidence(
        ts_code=CODE, events=(_event("company_news", source.source_id),), sources=(source,), statuses=(status,), as_of=NOW,
    )
    assert evidence.snapshot.coverage.news.state == "时效不足"
    assert "个股新闻来源数据时效不足" in evidence.data_gaps


def test_future_event_is_excluded_from_agent_timeline_and_disclosed() -> None:
    future = SourceReference(source_id="future-news", source_type="news", title="未来事件", published_at=datetime(2026, 8, 1), excerpt="不应进入事实包")
    evidence = build_news_research_evidence(
        ts_code=CODE,
        events=(VerifiedEvent(event_id="future", ts_code=CODE, kind="company_news", title="未来事件", occurred_at=datetime(2026, 8, 1), source_id=future.source_id),),
        sources=(future,), statuses=(_available_status("company_news", future.source_id),), as_of=NOW,
    )
    assert evidence.snapshot.timeline == ()
    assert "新闻事件时间晚于事实包时间：future-news" in evidence.data_gaps


def test_missing_event_source_downgrades_available_category() -> None:
    status = _available_status("announcements", "missing-announcement")
    evidence = build_news_research_evidence(
        ts_code=CODE, events=(_event("company_announcement", "missing-announcement"),),
        sources=(), statuses=(status,), as_of=NOW,
    )
    assert evidence.snapshot.coverage.announcements.state == "数据不足"
    assert "公告事件来源不可解析" in evidence.data_gaps


def test_conflicting_duplicate_source_is_rejected() -> None:
    one = _source("same")
    two = one.model_copy(update={"title": "冲突来源"})
    try:
        build_news_research_evidence(ts_code=CODE, events=(), sources=(one, two), statuses=(), as_of=NOW)
    except ValueError as error:
        assert "新闻来源冲突" in str(error)
    else:
        raise AssertionError("expected conflicting source to be rejected")


def test_future_source_status_is_not_presented_as_available() -> None:
    source = _source("news-status-future")
    future_status = SourceStatus(
        ts_code=CODE, domain=FactDomain.EVENT, provider="cached", endpoint="company_news",
        availability=FactAvailability.AVAILABLE, checked_at=datetime(2026, 8, 1),
        as_of=datetime(2026, 8, 1), source_ids=(source.source_id,),
    )
    evidence = build_news_research_evidence(
        ts_code=CODE, events=(_event("company_news", source.source_id),), sources=(source,),
        statuses=(future_status,), as_of=NOW,
    )
    assert evidence.snapshot.coverage.news.state == "数据无效"
    assert "个股新闻来源时间晚于事实包时间" in evidence.data_gaps


def test_future_linked_source_is_excluded_from_agent_timeline() -> None:
    source = SourceReference(
        source_id="source-future", source_type="news", title="未来来源",
        published_at=datetime(2026, 8, 1), excerpt="未来正文",
    )
    evidence = build_news_research_evidence(
        ts_code=CODE, events=(_event("company_news", source.source_id),), sources=(source,),
        statuses=(_available_status("company_news", source.source_id),), as_of=NOW,
    )
    assert evidence.snapshot.timeline == ()
    assert "新闻事件来源时间晚于事实包时间：source-future" in evidence.data_gaps


def test_news_freshness_uses_exact_thirty_day_boundary() -> None:
    as_of = datetime(2026, 7, 28, 9, 0)
    stale_time = datetime(2026, 6, 28, 8, 59)
    source = SourceReference(source_id="just-stale", source_type="news", title="边界来源", published_at=stale_time, excerpt="边界")
    status = SourceStatus(
        ts_code=CODE, domain=FactDomain.EVENT, provider="cached", endpoint="company_news",
        availability=FactAvailability.AVAILABLE, checked_at=stale_time, as_of=stale_time,
        source_ids=(source.source_id,),
    )
    evidence = build_news_research_evidence(
        ts_code=CODE,
        events=(VerifiedEvent(event_id="just-stale", ts_code=CODE, kind="company_news", title="边界", occurred_at=stale_time, source_id=source.source_id),),
        sources=(source,), statuses=(status,), as_of=as_of,
    )
    assert evidence.snapshot.coverage.news.state == "时效不足"


def test_future_status_checked_time_is_invalid_even_when_data_as_of_is_past() -> None:
    source = _source("future-check")
    status = SourceStatus(
        ts_code=CODE, domain=FactDomain.EVENT, provider="cached", endpoint="company_news",
        availability=FactAvailability.AVAILABLE, checked_at=datetime(2026, 8, 1),
        as_of=datetime(2026, 7, 27), source_ids=(source.source_id,),
    )
    evidence = build_news_research_evidence(
        ts_code=CODE, events=(_event("company_news", source.source_id),), sources=(source,),
        statuses=(status,), as_of=NOW,
    )
    assert evidence.snapshot.coverage.news.state == "数据无效"
    assert "个股新闻来源检查时间晚于事实包时间" in evidence.data_gaps
