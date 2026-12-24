"""Cache-only announcement and news facts for audited research packets.

This module makes no provider calls. A research run receives only events and
source records already persisted in SQLite, so an absent item is always a data
gap rather than evidence that an adverse event did not occur.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Sequence

from finscope.models import SourceReference
from finscope.research import FactAvailability, SourceStatus, VerifiedEvent


@dataclass(frozen=True)
class CoverageState:
    state: str
    reason: str | None = None


@dataclass(frozen=True)
class NewsCoverageFacts:
    announcements: CoverageState
    performance_forecasts: CoverageState
    news: CoverageState
    freshness: CoverageState


@dataclass(frozen=True)
class NewsCounts:
    announcements: int
    performance_forecasts: int
    news: int


@dataclass(frozen=True)
class NewsTimelineFact:
    event_id: str
    category: str
    title: str
    occurred_at: datetime
    source_id: str
    source_name: str | None
    url: str | None
    excerpt: str
    verified: bool


@dataclass(frozen=True)
class NewsSnapshot:
    ts_code: str
    as_of: datetime
    latest_event_at: datetime | None
    counts: NewsCounts
    timeline: tuple[NewsTimelineFact, ...]
    coverage: NewsCoverageFacts
    data_gaps: tuple[str, ...]


@dataclass(frozen=True)
class NewsResearchEvidence:
    snapshot: NewsSnapshot
    source: SourceReference
    raw_sources: tuple[SourceReference, ...]
    data_gaps: tuple[str, ...]

    @property
    def sources(self) -> tuple[SourceReference, ...]:
        seen: set[str] = set()
        return tuple(item for item in (self.source, *self.raw_sources)
                     if not (item.source_id in seen or seen.add(item.source_id)))

    @property
    def source_ids(self) -> tuple[str, ...]:
        return tuple(item.source_id for item in self.sources)

    @property
    def archival_snapshot_json(self) -> str:
        return json.dumps(asdict(self.snapshot), ensure_ascii=False,
                          default=lambda value: value.isoformat())

    @property
    def supplemental_source_ids_by_agent(self) -> dict[str, tuple[str, ...]]:
        return {"news_event_analyst": self.source_ids}


_CATEGORIES = ("company_announcement", "performance_forecast", "company_news")
_MAX_CACHE_AGE = timedelta(days=30)


def _category(event: VerifiedEvent) -> str | None:
    kind = event.kind.strip().lower().replace("-", "_").replace(" ", "_")
    if kind in _CATEGORIES:
        return kind
    if "forecast" in kind or "预告" in event.kind:
        return "performance_forecast"
    if "announcement" in kind or "公告" in event.kind:
        return "company_announcement"
    if "news" in kind or "新闻" in event.kind:
        return "company_news"
    return None


_FEEDS = {
    ("akshare", "stock_zh_a_disclosure_report_cninfo"): "company_announcement",
    ("akshare", "stock_notice_report"): "company_announcement",
    ("tushare", "anns"): "company_announcement",
    ("tushare", "anns_d"): "company_announcement",
    ("akshare", "stock_yjyg_em"): "performance_forecast",
    ("akshare", "stock_news_em"): "company_news",
}


def _status_for(statuses: Sequence[SourceStatus], category: str) -> SourceStatus | None:
    aliases = {
        "company_announcement": ("announcement", "公告"),
        "performance_forecast": ("forecast", "预告", "express"),
        "company_news": ("news", "新闻"),
    }[category]
    matched = []
    for status in statuses:
        endpoint = status.endpoint.lower()
        known = _FEEDS.get((status.provider.lower(), endpoint))
        if known == category or (known is None and any(word in endpoint for word in aliases)):
            matched.append(status)
    return max(matched, key=lambda item: (item.checked_at, item.availability is FactAvailability.AVAILABLE),
               default=None)


def _coverage(
    status: SourceStatus | None, count: int, label: str, *, unresolved_sources: int = 0,
    as_of: datetime,
) -> CoverageState:
    if unresolved_sources:
        return CoverageState("数据不足", f"{label}事件来源不可解析")
    if status is None:
        if count:
            return CoverageState("有缓存", f"{label}有记录，本次查询状态未知")
        return CoverageState("未覆盖", f"{label}来源未覆盖")
    reference_time = status.as_of or status.checked_at
    if reference_time > as_of:
        return CoverageState("数据无效", f"{label}来源时间晚于事实包时间")
    if status.checked_at > as_of:
        return CoverageState("数据无效", f"{label}来源检查时间晚于事实包时间")
    if as_of - reference_time > _MAX_CACHE_AGE:
        return CoverageState("时效不足", f"{label}来源数据时效不足")
    if status.availability is FactAvailability.AVAILABLE:
        if not count:
            return CoverageState("数据不足", f"{label}接口有返回，尚无可核验记录")
        return CoverageState("可用", None)
    if status.availability is FactAvailability.EMPTY:
        window = f"查询日期{status.checked_at:%Y-%m-%d}"
        if status.provider.lower() == "akshare" and status.endpoint == "stock_yjyg_em":
            from finscope.services.akshare_market_facts import AKShareMarketFactsProvider
            period = AKShareMarketFactsProvider._latest_forecast_period(status.checked_at)
            window += f"，报告期{period}"
        return CoverageState("查询为空", f"{label}本次查询未返回记录（{window}）")
    if status.error_code in {"timeout", "request_timeout"}:
        return CoverageState("超时", f"{label}本次查询超时")
    if status.availability is FactAvailability.STALE:
        return CoverageState("时效不足", f"{label}来源数据时效不足")
    reason = {
        FactAvailability.PERMISSION_DENIED: "来源权限不足",
        FactAvailability.NOT_COVERED: "来源未覆盖",
        FactAvailability.INVALID: "来源数据无效",
    }.get(status.availability, "来源不可用")
    return CoverageState("来源不可用", f"{label}{reason}")


def _freshness(latest: datetime | None, as_of: datetime) -> CoverageState:
    if latest is None:
        return CoverageState("未覆盖", "未找到可验证事件时间")
    if latest > as_of:
        return CoverageState("时效不足", "事件时间晚于事实包时间")
    if as_of - latest > _MAX_CACHE_AGE:
        return CoverageState("时效不足", "最新事件数据时效不足")
    return CoverageState("可用", None)


def _derived_source(snapshot: NewsSnapshot) -> SourceReference:
    c = snapshot.counts
    latest = snapshot.latest_event_at.strftime("%Y-%m-%d %H:%M") if snapshot.latest_event_at else "未覆盖"
    coverage = snapshot.coverage
    texts = sum(bool(row.excerpt.strip()) for row in snapshot.timeline
                if row.category == "company_announcement")
    return SourceReference(
        source_id=f"derived-news-{snapshot.ts_code}-{snapshot.as_of:%Y%m%d%H%M%S}",
        source_type="news", title=f"缓存公告与新闻事实包 {snapshot.ts_code}",
        published_at=snapshot.as_of,
        excerpt=(
            f"缓存范围内已验证事件：公告={c.announcements}条、业绩预告={c.performance_forecasts}条、"
            f"个股新闻={c.news}条；最新事件时间={latest}；"
            f"公告目录中附有摘录={texts}条。仅有标题时不能判断金额、结果或影响。"
            f"覆盖状态=公告:{coverage.announcements.state}、业绩预告:{coverage.performance_forecasts.state}、"
            f"个股新闻:{coverage.news.state}、事件时效:{coverage.freshness.state}；"
            f"数据缺口={'；'.join(snapshot.data_gaps) or '无'}。"
        ),
    )


def build_news_research_evidence(
    *, ts_code: str, events: Sequence[VerifiedEvent], sources: Sequence[SourceReference],
    statuses: Sequence[SourceStatus], as_of: datetime,
) -> NewsResearchEvidence:
    """Freeze relevant cached event facts without fetching or inferring risk."""
    own_events = tuple(event for event in events if event.ts_code == ts_code and _category(event) is not None)
    own_statuses = tuple(status for status in statuses if status.ts_code == ts_code)
    source_map: dict[str, SourceReference] = {}
    for source in sources:
        previous = source_map.get(source.source_id)
        if previous is not None and previous != source:
            raise ValueError(f"新闻来源冲突：{source.source_id}")
        source_map[source.source_id] = source.model_copy(deep=True)

    gaps: list[str] = []
    timeline: list[NewsTimelineFact] = []
    raw_sources: list[SourceReference] = []
    counts = {category: 0 for category in _CATEGORIES}
    unresolved_counts = {category: 0 for category in _CATEGORIES}
    for event in own_events:
        category = _category(event)
        assert category is not None
        if not event.verified:
            gaps.append(f"事件尚未核实：{event.source_id}")
            continue
        if event.occurred_at > as_of:
            gaps.append(f"新闻事件时间晚于事实包时间：{event.source_id}")
            continue
        source = source_map.get(event.source_id)
        if source is None:
            gaps.append(f"新闻事件来源不可解析：{event.source_id}")
            unresolved_counts[category] += 1
            continue
        if source.published_at > as_of:
            gaps.append(f"新闻事件来源时间晚于事实包时间：{event.source_id}")
            unresolved_counts[category] += 1
            continue
        counts[category] += 1
        raw_sources.append(source)
        timeline.append(NewsTimelineFact(
            event_id=event.event_id, category=category, title=event.title,
            occurred_at=event.occurred_at, source_id=source.source_id,
            source_name=source.title, url=str(source.url) if source.url else None,
            excerpt=source.excerpt, verified=event.verified,
        ))

    timeline.sort(key=lambda item: item.occurred_at, reverse=True)
    valid_statuses = tuple(s for s in own_statuses if s.checked_at <= as_of and (s.as_of or s.checked_at) <= as_of)

    def current_status(category):
        return _status_for(valid_statuses, category) or _status_for(own_statuses, category)

    announcement = _coverage(current_status("company_announcement"), counts["company_announcement"], "公告", unresolved_sources=unresolved_counts["company_announcement"], as_of=as_of)
    forecast = _coverage(current_status("performance_forecast"), counts["performance_forecast"], "业绩预告", unresolved_sources=unresolved_counts["performance_forecast"], as_of=as_of)
    news = _coverage(current_status("company_news"), counts["company_news"], "个股新闻", unresolved_sources=unresolved_counts["company_news"], as_of=as_of)
    latest = timeline[0].occurred_at if timeline else None
    freshness = _freshness(latest, as_of)
    for item in (announcement, forecast, news, freshness):
        if item.reason:
            gaps.append(item.reason)

    snapshot = NewsSnapshot(
        ts_code=ts_code, as_of=as_of, latest_event_at=latest,
        counts=NewsCounts(counts["company_announcement"], counts["performance_forecast"], counts["company_news"]),
        timeline=tuple(timeline), coverage=NewsCoverageFacts(announcement, forecast, news, freshness),
        data_gaps=tuple(dict.fromkeys(gaps)),
    )
    seen: set[str] = set()
    frozen_sources = tuple(source for source in raw_sources if not (source.source_id in seen or seen.add(source.source_id)))
    return NewsResearchEvidence(snapshot=snapshot, source=_derived_source(snapshot), raw_sources=frozen_sources,
                                data_gaps=snapshot.data_gaps)
