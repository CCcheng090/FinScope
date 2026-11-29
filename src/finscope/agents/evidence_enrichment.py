"""Optional external evidence enrichment, triggered only by an explicit action."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from finscope.models import SourceReference, StockEvent


class EvidenceEnrichmentError(RuntimeError):
    """A safe error indicating that optional external evidence is unavailable."""


@runtime_checkable
class EvidenceEnricher(Protocol):
    """Adds auditable sources to a selected event without changing its signal."""

    def enrich(self, event: StockEvent) -> list[SourceReference]: ...


def _as_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    try:
        # pandas Timestamp and ISO date strings both support this conversion.
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError as exc:
        raise EvidenceEnrichmentError("AKShare evidence contains an invalid date.") from exc


class AKShareEvidenceEnricher:
    """Collect compact company-profile and news sources from AKShare.

    It deliberately fetches only after the user clicks the evidence button.
    Failure of either optional endpoint does not fabricate evidence; sources
    from the other endpoint can still be returned.
    """

    def __init__(self, *, client: Any | None = None, news_limit: int = 5) -> None:
        if news_limit < 1:
            raise ValueError("news_limit must be positive")
        self._client = client
        self.news_limit = news_limit
        self.notices: tuple[str, ...] = ()

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        try:
            import akshare

            self._client = akshare
            return self._client
        except Exception as exc:  # pragma: no cover - environment dependent
            raise EvidenceEnrichmentError("AKShare is not installed or unavailable.") from exc

    @staticmethod
    def _records(frame: Any, endpoint: str) -> list[dict[str, Any]]:
        try:
            return frame.to_dict("records")
        except (AttributeError, TypeError, ValueError) as exc:
            raise EvidenceEnrichmentError(f"AKShare {endpoint} returned an invalid table.") from exc

    def enrich(self, event: StockEvent) -> list[SourceReference]:
        client = self._get_client()
        symbol = event.ts_code[:6]
        sources: list[SourceReference] = []
        notices: list[str] = []

        try:
            profile_rows = self._records(
                client.stock_individual_info_em(symbol=symbol), "company profile"
            )
            fields = [
                f"{row.get('item')}: {row.get('value')}"
                for row in profile_rows
                if str(row.get("item", "")) in {"总市值", "流通市值", "市盈率-动态", "市净率", "行业"}
                and row.get("value") not in (None, "")
            ]
            if fields:
                sources.append(SourceReference(
                    source_id=f"akshare-financial-{event.event_id}",
                    source_type="financial",
                    title=f"AKShare 公司与估值信息 {event.ts_code}",
                    published_at=datetime.now(),
                    excerpt="；".join(fields),
                ))
        except Exception:
            notices.append("公司与估值信息暂不可用")

        try:
            news_rows = self._records(client.stock_news_em(symbol=symbol), "stock news")
            for index, row in enumerate(news_rows[: self.news_limit], start=1):
                title = str(row.get("新闻标题") or row.get("标题") or "未命名新闻").strip()
                content = str(row.get("新闻内容") or row.get("内容") or "").strip()
                published = row.get("发布时间") or row.get("日期")
                if not title or published in (None, ""):
                    continue
                sources.append(SourceReference(
                    source_id=f"akshare-news-{event.event_id}-{index}",
                    source_type="news",
                    title=f"AKShare 新闻 · {title}",
                    published_at=_as_datetime(published),
                    excerpt=content[:600],
                ))
        except Exception:
            notices.append("个股新闻暂不可用")

        self.notices = tuple(notices)
        if not sources:
            raise EvidenceEnrichmentError("AKShare 未返回可引用的基本面或新闻证据。")
        return sources


class CompositeEvidenceEnricher:
    """Combine independent enrichers while allowing optional sources to fail."""

    def __init__(self, enrichers: Sequence[EvidenceEnricher]) -> None:
        self.enrichers = tuple(enrichers)

    def enrich(self, event: StockEvent) -> list[SourceReference]:
        sources: list[SourceReference] = []
        for enricher in self.enrichers:
            try:
                sources.extend(enricher.enrich(event))
            except EvidenceEnrichmentError:
                continue
        if not sources:
            raise EvidenceEnrichmentError("No optional evidence source is currently available.")
        return sources
