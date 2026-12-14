"""Strict AKShare adapters for industry, raw valuation and company events.

This module only converts provider responses into source-backed facts.  It
does not score raw PE/PB values and it never turns news text into a hard-risk
decision.  Those deterministic policies belong to later, separately audited
stages.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from hashlib import sha256
from math import isfinite
from threading import Lock
from typing import Any, Literal

from finscope.models import SourceReference
from finscope.research import (
    FactAvailability,
    FactDomain,
    IndustryKind,
    IndustryProfile,
    SourceStatus,
    ValuationSnapshot,
    VerifiedEvent,
)


PROFILE_ENDPOINT = "stock_individual_info_em"
ANNOUNCEMENT_ENDPOINT = "stock_notice_report"
CNINFO_ANNOUNCEMENT_ENDPOINT = "stock_zh_a_disclosure_report_cninfo"
NEWS_ENDPOINT = "stock_news_em"
PERFORMANCE_FORECAST_ENDPOINT = "stock_yjyg_em"
_FORECAST_CACHE_LOCK = Lock()
_FORECAST_CACHE: dict[str, tuple[datetime, list[dict[str, Any]]]] = {}
_FORECAST_CACHE_TTL = timedelta(minutes=30)


@dataclass(frozen=True, slots=True)
class MarketProfileFacts:
    """Industry and raw valuation facts from one company-profile response."""

    industry: IndustryProfile | None
    valuation: ValuationSnapshot | None
    sources: tuple[SourceReference, ...]
    statuses: tuple[SourceStatus, ...]


@dataclass(frozen=True, slots=True)
class EventFacts:
    """Source-backed events and the status of the endpoint that supplied them."""

    events: tuple[VerifiedEvent, ...]
    sources: tuple[SourceReference, ...]
    status: SourceStatus


def _safe_number(value: object) -> float | None:
    if value in (None, "", "-"):
        return None
    try:
        parsed = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


def _as_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    text = str(value or "").strip()
    if not text:
        return None
    normalized = text.replace("/", "-").replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized).replace(tzinfo=None)
    except ValueError:
        pass
    for pattern in ("%Y%m%d", "%Y-%m-%d %H:%M", "%Y年%m月%d日"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    return None


def _records(frame: Any) -> list[dict[str, Any]]:
    records = frame.to_dict("records")
    if not isinstance(records, list) or any(not isinstance(row, dict) for row in records):
        raise ValueError("invalid table")
    return records


def _source_url(value: object) -> str | None:
    text = str(value or "").strip()
    return text if text.startswith(("https://", "http://")) else None


def _stable_suffix(*values: object) -> str:
    payload = "\x1f".join(str(value or "").strip() for value in values)
    return sha256(payload.encode("utf-8")).hexdigest()[:12]


def _stock_symbol(value: object) -> str:
    """Normalize codes that tabular providers may expose as int/float/text."""

    if isinstance(value, int):
        return f"{value:06d}"
    if isinstance(value, float) and value.is_integer():
        return f"{int(value):06d}"
    text = str(value or "").strip()
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    return text.zfill(6) if text.isdigit() else text


def _industry_kind(name: str) -> IndustryKind:
    financial_markers = (
        "银行", "证券", "券商", "保险", "多元金融", "金融服务", "信托", "期货",
    )
    return (
        IndustryKind.FINANCIAL
        if any(marker in name for marker in financial_markers)
        else IndustryKind.NON_FINANCIAL
    )


class AKShareMarketFactsProvider:
    """Fetch AKShare market facts only when an explicit refresh calls it."""

    def __init__(self, *, client: Any | None = None, news_limit: int = 10) -> None:
        if news_limit < 1:
            raise ValueError("news_limit must be positive")
        self._client = client
        self.news_limit = news_limit

    def _client_or_import(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            import akshare

            self._client = akshare
            return akshare
        except Exception as exc:  # pragma: no cover - environment dependent
            raise RuntimeError("AKShare is unavailable") from exc

    @staticmethod
    def _status(
        ts_code: str,
        domain: FactDomain,
        endpoint: str,
        availability: FactAvailability,
        checked_at: datetime,
        *,
        as_of: datetime | None = None,
        source_ids: tuple[str, ...] = (),
        error_code: str | None = None,
    ) -> SourceStatus:
        return SourceStatus(
            ts_code=ts_code,
            domain=domain,
            provider="AKShare",
            endpoint=endpoint,
            availability=availability,
            checked_at=checked_at,
            as_of=as_of,
            source_ids=source_ids,
            error_code=error_code,
        )

    def fetch_profile(
        self, ts_code: str, *, checked_at: datetime | None = None
    ) -> MarketProfileFacts:
        """Return verified industry plus unscored raw PE/PB values."""

        now = checked_at or datetime.now()
        try:
            frame = self._client_or_import().stock_individual_info_em(symbol=ts_code[:6])
        except Exception:
            statuses = tuple(
                self._status(
                    ts_code, domain, PROFILE_ENDPOINT, FactAvailability.UNAVAILABLE,
                    now, error_code="request_failed",
                )
                for domain in (FactDomain.INDUSTRY, FactDomain.VALUATION)
            )
            return MarketProfileFacts(None, None, (), statuses)
        try:
            rows = _records(frame)
        except Exception:
            statuses = tuple(
                self._status(
                    ts_code, domain, PROFILE_ENDPOINT, FactAvailability.INVALID,
                    now, error_code="invalid_response",
                )
                for domain in (FactDomain.INDUSTRY, FactDomain.VALUATION)
            )
            return MarketProfileFacts(None, None, (), statuses)

        fields = {
            str(row.get("item") or row.get("项目") or "").strip(): row.get("value", row.get("值"))
            for row in rows
        }
        industry_name = str(fields.get("行业") or "").strip()
        # Dynamic PE and TTM PE are different facts.  Never relabel the
        # commonly returned dynamic value as ``pe_ttm`` merely to fill data.
        pe_ttm = _safe_number(fields.get("市盈率(TTM)"))
        pe_dynamic = _safe_number(fields.get("市盈率-动态"))
        pb = _safe_number(fields.get("市净率"))
        if not industry_name and pe_ttm is None and pe_dynamic is None and pb is None:
            availability = FactAvailability.EMPTY if not rows else FactAvailability.INVALID
            statuses = tuple(
                self._status(
                    ts_code, domain, PROFILE_ENDPOINT, availability, now,
                    error_code=None if availability is FactAvailability.EMPTY else "invalid_response",
                )
                for domain in (FactDomain.INDUSTRY, FactDomain.VALUATION)
            )
            return MarketProfileFacts(None, None, (), statuses)

        source_id = f"akshare-profile-{ts_code}-{now:%Y%m%d%H%M%S}"
        excerpt_parts = []
        if industry_name:
            excerpt_parts.append(f"行业={industry_name}")
        if pe_ttm is not None:
            excerpt_parts.append(f"PE(TTM)={pe_ttm:g}")
        if pe_dynamic is not None:
            excerpt_parts.append(f"动态PE={pe_dynamic:g}（仅展示，不写入PE(TTM)）")
        if pb is not None:
            excerpt_parts.append(f"PB={pb:g}")
        source = SourceReference(
            source_id=source_id,
            source_type="financial",
            title=f"AKShare 公司行业与原始估值 {ts_code}",
            published_at=now,
            excerpt="；".join(excerpt_parts) + "；未提供行业/历史分位，不得据此计算估值得分。",
        )

        industry = None
        if industry_name:
            industry = IndustryProfile(
                ts_code=ts_code,
                industry_name=industry_name,
                industry_kind=_industry_kind(industry_name),
                source_id=source_id,
                updated_at=now,
            )
        valuation = None
        if pe_ttm is not None or pb is not None:
            valuation = ValuationSnapshot(
                ts_code=ts_code,
                as_of=now,
                source_ids=(source_id,),
                pe_ttm=pe_ttm,
                pb=pb,
                industry_name=industry_name or None,
                # AKShare profile does not supply comparable percentiles.
                industry_pe_percentile=None,
                industry_pb_percentile=None,
            )
        statuses = (
            self._status(
                ts_code,
                FactDomain.INDUSTRY,
                PROFILE_ENDPOINT,
                FactAvailability.AVAILABLE if industry else FactAvailability.EMPTY,
                now,
                as_of=now if industry else None,
                source_ids=(source_id,) if industry else (),
            ),
            self._status(
                ts_code,
                FactDomain.VALUATION,
                PROFILE_ENDPOINT,
                FactAvailability.AVAILABLE if valuation else FactAvailability.EMPTY,
                now,
                as_of=now if valuation else None,
                source_ids=(source_id,) if valuation else (),
            ),
        )
        return MarketProfileFacts(industry, valuation, (source,), statuses)

    def _fetch_cninfo_announcements(
        self, client: Any, ts_code: str, now: datetime,
    ) -> EventFacts | None:
        loader = getattr(client, "stock_zh_a_disclosure_report_cninfo", None)
        if not callable(loader):
            return None
        start_date = (now - timedelta(days=90)).strftime("%Y%m%d")
        end_date = now.strftime("%Y%m%d")
        try:
            try:
                frame = loader(
                    symbol=ts_code[:6],
                    market="沪深京",
                    start_date=start_date,
                    end_date=end_date,
                )
            except TypeError:
                frame = loader(
                    symbol=ts_code[:6],
                    start_date=start_date,
                    end_date=end_date,
                )
            rows = _records(frame)
        except Exception:
            return None
        return self._convert_event_rows(
            ts_code=ts_code,
            checked_at=now,
            endpoint=CNINFO_ANNOUNCEMENT_ENDPOINT,
            source_type="announcement",
            kind="company_announcement",
            rows=rows,
            title_keys=("公告标题", "标题"),
            date_keys=("公告时间", "公告日期", "发布时间", "日期"),
            content_keys=("公告类型", "内容"),
            url_keys=("公告链接", "网址", "链接"),
        )

    def fetch_announcements(
        self, ts_code: str, *, checked_at: datetime | None = None
    ) -> EventFacts:
        """Fetch a stock-specific recent official-announcement ledger."""

        now = checked_at or datetime.now()
        client = self._client_or_import()
        try:
            frame = client.stock_individual_notice_report(
                security=ts_code[:6],
                symbol="全部",
                begin_date=(now - timedelta(days=180)).strftime("%Y%m%d"),
                end_date=now.strftime("%Y%m%d"),
            )
            rows = _records(frame)
            return self._convert_event_rows(
                ts_code=ts_code,
                checked_at=now,
                endpoint="stock_individual_notice_report",
                source_type="announcement",
                kind="company_announcement",
                rows=rows,
                title_keys=("公告标题", "标题"),
                date_keys=("公告日期", "发布时间", "日期"),
                content_keys=("公告类型", "内容"),
                url_keys=("网址", "公告链接", "链接"),
            )
        except Exception:
            cninfo = self._fetch_cninfo_announcements(client, ts_code, now)
            if cninfo is not None:
                return cninfo
            try:
                frame = client.stock_notice_report(
                    symbol="全部", date=now.strftime("%Y%m%d")
                )
                rows = _records(frame)
            except Exception:
                return EventFacts(
                    (), (), self._status(
                        ts_code, FactDomain.EVENT, CNINFO_ANNOUNCEMENT_ENDPOINT,
                        FactAvailability.UNAVAILABLE, now, error_code="request_failed",
                    )
                )
        try:
            rows = _records(frame)
        except Exception:
            return EventFacts(
                (), (), self._status(
                    ts_code, FactDomain.EVENT, ANNOUNCEMENT_ENDPOINT,
                    FactAvailability.INVALID, now, error_code="invalid_response",
                )
            )

        symbol = ts_code[:6]
        target_rows = [row for row in rows if _stock_symbol(row.get("代码")) == symbol]
        if not target_rows:
            cninfo = self._fetch_cninfo_announcements(client, ts_code, now)
            if cninfo is not None and cninfo.status.availability is FactAvailability.AVAILABLE:
                return cninfo
        return self._convert_event_rows(
            ts_code=ts_code,
            checked_at=now,
            endpoint=ANNOUNCEMENT_ENDPOINT,
            source_type="announcement",
            kind="company_announcement",
            rows=target_rows,
            title_keys=("公告标题", "标题"),
            date_keys=("公告日期", "发布时间", "日期"),
            content_keys=("公告类型", "内容"),
            url_keys=("网址", "公告链接", "链接"),
        )

    def fetch_news(
        self, ts_code: str, *, checked_at: datetime | None = None
    ) -> EventFacts:
        """Fetch company news as evidence only, never as a hard-risk verdict."""

        now = checked_at or datetime.now()
        try:
            frame = self._client_or_import().stock_news_em(symbol=ts_code[:6])
        except Exception:
            return EventFacts(
                (), (), self._status(
                    ts_code, FactDomain.EVENT, NEWS_ENDPOINT,
                    FactAvailability.UNAVAILABLE, now, error_code="request_failed",
                )
            )
        try:
            rows = _records(frame)
        except Exception:
            return EventFacts(
                (), (), self._status(
                    ts_code, FactDomain.EVENT, NEWS_ENDPOINT,
                    FactAvailability.INVALID, now, error_code="invalid_response",
                )
            )
        return self._convert_event_rows(
            ts_code=ts_code,
            checked_at=now,
            endpoint=NEWS_ENDPOINT,
            source_type="news",
            kind="company_news",
            rows=rows[: self.news_limit],
            title_keys=("新闻标题", "标题"),
            date_keys=("发布时间", "日期"),
            content_keys=("新闻内容", "内容", "文章来源"),
            url_keys=("新闻链接", "网址", "链接"),
        )

    @staticmethod
    def _latest_forecast_period(checked_at: datetime) -> str:
        if checked_at.month >= 10:
            return f"{checked_at.year}1231"
        if checked_at.month >= 7:
            return f"{checked_at.year}0630"
        if checked_at.month >= 4:
            return f"{checked_at.year}0331"
        return f"{checked_at.year - 1}1231"

    def fetch_performance_forecasts(
        self, ts_code: str, *, checked_at: datetime | None = None,
    ) -> EventFacts:
        """Fetch the current report-period forecast facts, never infer from news."""

        now = checked_at or datetime.now()
        period = self._latest_forecast_period(now)
        use_cache = self._client is None
        rows: list[dict[str, Any]] | None = None
        if use_cache:
            with _FORECAST_CACHE_LOCK:
                cached = _FORECAST_CACHE.get(period)
                if cached is not None and (datetime.now() - cached[0]) <= _FORECAST_CACHE_TTL:
                    rows = cached[1]
        if rows is None:
            try:
                rows = _records(self._client_or_import().stock_yjyg_em(date=period))
            except Exception:
                return EventFacts(
                    (), (), self._status(
                        ts_code, FactDomain.EVENT, PERFORMANCE_FORECAST_ENDPOINT,
                        FactAvailability.UNAVAILABLE, now, error_code="request_failed",
                    )
                )
            if use_cache:
                with _FORECAST_CACHE_LOCK:
                    _FORECAST_CACHE[period] = (datetime.now(), rows)
        symbol = ts_code[:6]
        target_rows = [row for row in rows if _stock_symbol(row.get("股票代码")) == symbol]
        return self._convert_event_rows(
            ts_code=ts_code,
            checked_at=now,
            endpoint=PERFORMANCE_FORECAST_ENDPOINT,
            source_type="announcement",
            kind="performance_forecast",
            rows=target_rows,
            title_keys=("业绩变动",),
            date_keys=("公告日期",),
            content_keys=("预告类型", "业绩变动原因"),
            url_keys=(),
            title_prefix="业绩预告：",
        )

    def _convert_event_rows(
        self,
        *,
        ts_code: str,
        checked_at: datetime,
        endpoint: str,
        source_type: Literal["announcement", "news"],
        kind: str,
        rows: list[dict[str, Any]],
        title_keys: tuple[str, ...],
        date_keys: tuple[str, ...],
        content_keys: tuple[str, ...],
        url_keys: tuple[str, ...],
        title_prefix: str = "",
    ) -> EventFacts:
        sources: list[SourceReference] = []
        events: list[VerifiedEvent] = []
        for row in rows:
            title = next((str(row.get(key) or "").strip() for key in title_keys if row.get(key)), "")
            occurred_at = next(
                (
                    parsed
                    for key in date_keys
                    if row.get(key) and (parsed := _as_datetime(row.get(key))) is not None
                ),
                None,
            )
            if not title or occurred_at is None or occurred_at > checked_at:
                continue
            title = f"{title_prefix}{title}"
            content = next((str(row.get(key) or "").strip() for key in content_keys if row.get(key)), "")
            url = next(
                (
                    parsed
                    for key in url_keys
                    if row.get(key) and (parsed := _source_url(row.get(key))) is not None
                ),
                None,
            )
            suffix = _stable_suffix(ts_code, kind, occurred_at.isoformat(), title, url)
            source_id = f"akshare-{source_type}-{ts_code}-{suffix}"
            source = SourceReference(
                source_id=source_id,
                source_type=source_type,
                title=f"AKShare {'公司公告' if source_type == 'announcement' else '个股新闻'} · {title}",
                published_at=occurred_at,
                url=url,
                excerpt=content[:600],
            )
            sources.append(source)
            events.append(VerifiedEvent(
                event_id=f"{kind}-{ts_code}-{suffix}",
                ts_code=ts_code,
                kind=kind,
                title=title,
                occurred_at=occurred_at,
                source_id=source_id,
                verified=True,
                # Deliberately no severity: news/announcement ingestion is not
                # an audited hard-risk classifier.
                severity=None,
            ))
        if not events:
            availability = FactAvailability.EMPTY if not rows else FactAvailability.INVALID
            status = self._status(
                ts_code,
                FactDomain.EVENT,
                endpoint,
                availability,
                checked_at,
                error_code=None if availability is FactAvailability.EMPTY else "invalid_response",
            )
            return EventFacts((), (), status)
        source_ids = tuple(source.source_id for source in sources)
        status = self._status(
            ts_code,
            FactDomain.EVENT,
            endpoint,
            FactAvailability.AVAILABLE,
            checked_at,
            as_of=max(event.occurred_at for event in events),
            source_ids=source_ids,
        )
        return EventFacts(tuple(events), tuple(sources), status)
