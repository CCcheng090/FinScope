"""Tushare fallback for auditable industry and raw valuation facts."""

from __future__ import annotations

from datetime import datetime
from math import isfinite
from typing import Any, Sequence

from finscope.models import SourceReference
from finscope.research import (
    FactAvailability,
    FactDomain,
    IndustryKind,
    IndustryProfile,
    SourceStatus,
    ValuationSnapshot,
)
from finscope.services.akshare_market_facts import EventFacts, MarketProfileFacts
from finscope.research import VerifiedEvent
from finscope.research.risk_checks import VerifiedSecurityName


class SecurityNameFacts:
    """A single source-backed security-name fact for the ST/delisting check."""

    def __init__(
        self,
        security_name: VerifiedSecurityName | None,
        sources: tuple[SourceReference, ...],
        status: SourceStatus,
    ) -> None:
        self.security_name = security_name
        self.sources = sources
        self.status = status


def _number(value: object) -> float | None:
    if value in (None, "", "-"):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


def _date(value: object) -> datetime | None:
    try:
        return datetime.strptime(str(value), "%Y%m%d")
    except (TypeError, ValueError):
        return None


def _industry_kind(name: str) -> IndustryKind:
    financial_markers = ("银行", "证券", "券商", "保险", "多元金融", "金融服务", "信托", "期货")
    return IndustryKind.FINANCIAL if any(marker in name for marker in financial_markers) else IndustryKind.NON_FINANCIAL


class TushareMarketFactsProvider:
    """Fetch only source-backed facts that Tushare can actually provide.

    Tushare supplies a stock's industry and raw PE/PB.  It does not supply an
    auditable industry percentile in this request, so raw multiples remain
    visible facts and never become a valuation score by themselves.
    """

    def __init__(self, *, client: Any) -> None:
        self.client = client

    def fetch_security_name(
        self, ts_code: str, *, checked_at: datetime | None = None,
    ) -> SecurityNameFacts:
        """Fetch the current exchange/provider name for a narrow ST marker check.

        The saved watchlist label is intentionally not used as a risk fact:
        only a provider response can make ST/退市 *absent* verifiable.  An
        empty or failed response deliberately leaves the risk scope uncovered.
        """

        now = checked_at or datetime.now()
        try:
            rows = self.client.stock_basic(
                ts_code=ts_code, fields="ts_code,name",
            ).to_dict("records")
        except Exception:
            return SecurityNameFacts(
                None,
                (),
                SourceStatus(
                    ts_code=ts_code,
                    domain=FactDomain.HARD_RISK,
                    provider="Tushare",
                    endpoint="stock_basic_name",
                    availability=FactAvailability.UNAVAILABLE,
                    checked_at=now,
                    error_code="request_failed",
                ),
            )

        name = next(
            (
                str(row.get("name") or "").strip()
                for row in rows
                if str(row.get("ts_code") or "").strip() == ts_code
                and str(row.get("name") or "").strip()
            ),
            "",
        )
        if not name:
            return SecurityNameFacts(
                None,
                (),
                SourceStatus(
                    ts_code=ts_code,
                    domain=FactDomain.HARD_RISK,
                    provider="Tushare",
                    endpoint="stock_basic_name",
                    availability=FactAvailability.EMPTY,
                    checked_at=now,
                ),
            )
        source_id = f"tushare-security-name-{ts_code}-{now:%Y%m%d%H%M%S}"
        source = SourceReference(
            source_id=source_id,
            source_type="market",
            title=f"Tushare 证券名称 {ts_code}",
            published_at=now,
            excerpt=(
                f"证券名称={name}；仅用于截至 {now:%Y-%m-%d %H:%M} 的 "
                "ST/退市名称标识核查。"
            ),
        )
        return SecurityNameFacts(
            VerifiedSecurityName(name=name, as_of=now, source_id=source_id),
            (source,),
            SourceStatus(
                ts_code=ts_code,
                domain=FactDomain.HARD_RISK,
                provider="Tushare",
                endpoint="stock_basic_name",
                availability=FactAvailability.AVAILABLE,
                checked_at=now,
                as_of=now,
                source_ids=(source_id,),
            ),
        )

    def fetch_industry(self, ts_code: str, *, checked_at: datetime | None = None) -> MarketProfileFacts:
        """Fetch only the industry field used by an explicitly refreshed ranking.

        This avoids the daily-basic request that the full research profile also
        needs, because a market ranking only needs a source-backed industry
        label and must not spend quota fetching unused valuation facts.
        """

        return self.fetch_industries((ts_code,), checked_at=checked_at)[ts_code]

    def fetch_industries(
        self, ts_codes: Sequence[str], *, checked_at: datetime | None = None,
    ) -> dict[str, MarketProfileFacts]:
        """Resolve many ranking industries with exactly one ``stock_basic`` request."""

        now = checked_at or datetime.now()
        requested = tuple(dict.fromkeys(ts_codes))
        if not requested:
            return {}
        try:
            basics = self.client.stock_basic(
                exchange="", list_status="L", fields="ts_code,industry",
            ).to_dict("records")
        except Exception:
            return {
                ts_code: MarketProfileFacts(None, None, (), (SourceStatus(
                    ts_code=ts_code, domain=FactDomain.INDUSTRY, provider="Tushare",
                    endpoint="stock_basic", availability=FactAvailability.UNAVAILABLE,
                    checked_at=now, error_code="request_failed",
                ),))
                for ts_code in requested
            }
        industry_by_code = {
            str(item.get("ts_code") or "").strip(): str(item.get("industry") or "").strip()
            for item in basics
        }
        results: dict[str, MarketProfileFacts] = {}
        for ts_code in requested:
            industry_name = industry_by_code.get(ts_code, "")
            if not industry_name:
                results[ts_code] = MarketProfileFacts(None, None, (), (SourceStatus(
                    ts_code=ts_code, domain=FactDomain.INDUSTRY, provider="Tushare",
                    endpoint="stock_basic", availability=FactAvailability.EMPTY, checked_at=now,
                ),))
                continue
            source_id = f"tushare-ranking-industry-{ts_code}-{now:%Y%m%d%H%M%S}"
            source = SourceReference(
                source_id=source_id, source_type="financial",
                title=f"Tushare 排行榜行业 {ts_code}", published_at=now,
                excerpt=f"行业={industry_name}；该字段仅作为排行榜行业展示，不用于评分。",
            )
            industry = IndustryProfile(
                ts_code=ts_code, industry_name=industry_name, industry_kind=_industry_kind(industry_name),
                source_id=source_id, updated_at=now,
            )
            status = SourceStatus(
                ts_code=ts_code, domain=FactDomain.INDUSTRY, provider="Tushare",
                endpoint="stock_basic", availability=FactAvailability.AVAILABLE,
                checked_at=now, as_of=now, source_ids=(source_id,),
            )
            results[ts_code] = MarketProfileFacts(industry, None, (source,), (status,))
        return results

    def fetch_profile(self, ts_code: str, *, checked_at: datetime | None = None) -> MarketProfileFacts:
        now = checked_at or datetime.now()
        try:
            basics = self.client.stock_basic(
                ts_code=ts_code, fields="ts_code,industry",
            ).to_dict("records")
            industry_request_failed = False
        except Exception:
            basics = []
            industry_request_failed = True
        try:
            daily = self.client.daily_basic(
                ts_code=ts_code, fields="ts_code,trade_date,pe_ttm,pb,ps,ps_ttm",
            ).to_dict("records")
        except Exception:
            daily = []
            valuation_request_failed = True
        else:
            valuation_request_failed = False

        basic = next((item for item in basics if str(item.get("ts_code")) == ts_code), {})
        industry_name = str(basic.get("industry") or "").strip()
        eligible_daily = [
            item for item in daily
            if _date(item.get("trade_date")) is not None and _date(item.get("trade_date")) <= now
        ]
        latest = max(eligible_daily, key=lambda item: str(item.get("trade_date"))) if eligible_daily else {}
        as_of = _date(latest.get("trade_date"))
        pe_ttm, pb = _number(latest.get("pe_ttm")), _number(latest.get("pb"))
        ps_mrq, ps_ttm = _number(latest.get("ps")), _number(latest.get("ps_ttm"))
        source_id = f"tushare-market-profile-{ts_code}-{now:%Y%m%d%H%M%S}"
        source = SourceReference(
            source_id=source_id,
            source_type="financial",
            title=f"Tushare 行业与原始估值 {ts_code}",
            published_at=now,
            excerpt=(
                f"行业={industry_name or '未返回'}；PE(TTM)={pe_ttm if pe_ttm is not None else '未返回'}；"
                f"PB={pb if pb is not None else '未返回'}；PS(MRQ)={ps_mrq if ps_mrq is not None else '未返回'}；PS(TTM)={ps_ttm if ps_ttm is not None else '未返回'}；估值分位未由该接口提供，不能据此计算估值得分。"
            ),
        )
        industry = IndustryProfile(
            ts_code=ts_code, industry_name=industry_name, industry_kind=_industry_kind(industry_name),
            source_id=source_id, updated_at=now,
        ) if industry_name else None
        valuation = ValuationSnapshot(
            ts_code=ts_code, as_of=as_of or now, source_ids=(source_id,), pe_ttm=pe_ttm, pb=pb, ps_mrq=ps_mrq, ps_ttm=ps_ttm,
            industry_name=industry_name or None,
        ) if any(item is not None for item in (pe_ttm, pb, ps_mrq, ps_ttm)) else None
        statuses = (
            SourceStatus(
                ts_code=ts_code, domain=FactDomain.INDUSTRY, provider="Tushare",
                endpoint="stock_basic",
                availability=(FactAvailability.UNAVAILABLE if industry_request_failed
                              else FactAvailability.AVAILABLE if industry else FactAvailability.EMPTY),
                checked_at=now, as_of=now if industry else None, source_ids=(source_id,) if industry else (),
                error_code="request_failed" if industry_request_failed else None,
            ),
            SourceStatus(
                ts_code=ts_code, domain=FactDomain.VALUATION, provider="Tushare",
                endpoint="daily_basic",
                availability=(FactAvailability.UNAVAILABLE if valuation_request_failed
                              else FactAvailability.AVAILABLE if valuation else FactAvailability.EMPTY),
                checked_at=now, as_of=valuation.as_of if valuation else None, source_ids=(source_id,) if valuation else (),
                error_code="request_failed" if valuation_request_failed else None,
            ),
        )
        sources = (source,) if industry or valuation else ()
        return MarketProfileFacts(industry, valuation, sources, statuses)

    def fetch_announcements(self, ts_code: str, *, checked_at: datetime | None = None) -> EventFacts:
        """Use Tushare report-announcement metadata when the public feed fails.

        These records are evidence only.  No title is converted into a risk
        flag or a score without a separate verified impact rule.
        """

        now = checked_at or datetime.now()
        try:
            rows = self.client.anns(
                ts_code=ts_code, fields="ts_code,ann_date,end_date,ann_type",
            ).to_dict("records")
        except Exception:
            return EventFacts((), (), SourceStatus(
                ts_code=ts_code, domain=FactDomain.EVENT, provider="Tushare", endpoint="anns",
                availability=FactAvailability.UNAVAILABLE, checked_at=now, error_code="request_failed",
            ))
        sources: list[SourceReference] = []
        events: list[VerifiedEvent] = []
        for row in rows:
            announced_at = _date(row.get("ann_date"))
            title = str(row.get("ann_type") or "").strip()
            if announced_at is None or announced_at > now or not title:
                continue
            source_id = f"tushare-announcement-{ts_code}-{announced_at:%Y%m%d}-{len(events)}"
            sources.append(SourceReference(
                source_id=source_id, source_type="announcement",
                title=f"Tushare 报告公告 {ts_code} · {title}", published_at=announced_at,
                excerpt=f"公告日期 {announced_at:%Y-%m-%d}；报告期 {row.get('end_date') or '未返回'}；类型 {title}。",
            ))
            events.append(VerifiedEvent(
                event_id=f"official-announcement-{ts_code}-{announced_at:%Y%m%d}-{len(events)}",
                ts_code=ts_code, kind="official_announcement", title=title,
                occurred_at=announced_at, source_id=source_id, verified=True,
            ))
        if not events:
            return EventFacts((), (), SourceStatus(
                ts_code=ts_code, domain=FactDomain.EVENT, provider="Tushare", endpoint="anns",
                availability=FactAvailability.EMPTY, checked_at=now,
            ))
        return EventFacts(tuple(events), tuple(sources), SourceStatus(
            ts_code=ts_code, domain=FactDomain.EVENT, provider="Tushare", endpoint="anns",
            availability=FactAvailability.AVAILABLE, checked_at=now,
            as_of=max(event.occurred_at for event in events),
            source_ids=tuple(source.source_id for source in sources),
        ))
