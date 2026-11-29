"""Baostock fallback for source-backed market-ranking industry labels."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Sequence

from finscope.models import SourceReference
from finscope.research import FactAvailability, FactDomain, IndustryKind, IndustryProfile, SourceStatus
from finscope.services.akshare_market_facts import MarketProfileFacts


def _industry_kind(name: str) -> IndustryKind:
    financial_markers = ("银行", "证券", "券商", "保险", "金融", "信托", "期货")
    return IndustryKind.FINANCIAL if any(marker in name for marker in financial_markers) else IndustryKind.NON_FINANCIAL


def _ts_code(value: object) -> str | None:
    text = str(value or "").strip().lower()
    if "." not in text:
        return None
    exchange, code = text.split(".", maxsplit=1)
    suffix = {"sh": "SH", "sz": "SZ", "bj": "BJ"}.get(exchange)
    return f"{code.zfill(6)}.{suffix}" if suffix and code.isdigit() else None


class BaostockMarketFactsProvider:
    """Read a complete, real industry directory in one Baostock request."""

    def __init__(self, *, client: Any | None = None) -> None:
        self._client = client

    def _client_or_import(self) -> Any:
        if self._client is not None:
            return self._client
        import baostock

        self._client = baostock
        return baostock

    def fetch_industries(
        self, ts_codes: Sequence[str], *, checked_at: datetime | None = None,
    ) -> dict[str, MarketProfileFacts]:
        now = checked_at or datetime.now()
        requested = tuple(dict.fromkeys(ts_codes))
        if not requested:
            return {}
        try:
            client = self._client_or_import()
            login = client.login()
            if str(getattr(login, "error_code", "")) != "0":
                raise RuntimeError("login_failed")
            try:
                result = client.query_stock_industry()
                if str(getattr(result, "error_code", "")) != "0":
                    raise RuntimeError("request_failed")
                fields = list(result.fields)
                rows: dict[str, str] = {}
                while result.next():
                    record = dict(zip(fields, result.get_row_data()))
                    ts_code = _ts_code(record.get("code"))
                    industry = str(record.get("industry") or "").strip()
                    if ts_code and industry:
                        rows[ts_code] = industry
            finally:
                client.logout()
        except Exception:
            return {
                ts_code: MarketProfileFacts(None, None, (), (SourceStatus(
                    ts_code=ts_code, domain=FactDomain.INDUSTRY, provider="Baostock",
                    endpoint="query_stock_industry", availability=FactAvailability.UNAVAILABLE,
                    checked_at=now, error_code="request_failed",
                ),))
                for ts_code in requested
            }

        results: dict[str, MarketProfileFacts] = {}
        for ts_code in requested:
            industry_name = rows.get(ts_code, "")
            if not industry_name:
                results[ts_code] = MarketProfileFacts(None, None, (), (SourceStatus(
                    ts_code=ts_code, domain=FactDomain.INDUSTRY, provider="Baostock",
                    endpoint="query_stock_industry", availability=FactAvailability.EMPTY,
                    checked_at=now,
                ),))
                continue
            source_id = f"baostock-ranking-industry-{ts_code}-{now:%Y%m%d%H%M%S}"
            source = SourceReference(
                source_id=source_id, source_type="financial",
                title=f"Baostock 排行榜行业 {ts_code}", published_at=now,
                excerpt=f"行业={industry_name}；分类口径=证监会行业分类；该字段仅用于排行榜展示。",
            )
            industry = IndustryProfile(
                ts_code=ts_code, industry_name=industry_name,
                industry_kind=_industry_kind(industry_name), source_id=source_id, updated_at=now,
            )
            status = SourceStatus(
                ts_code=ts_code, domain=FactDomain.INDUSTRY, provider="Baostock",
                endpoint="query_stock_industry", availability=FactAvailability.AVAILABLE,
                checked_at=now, as_of=now, source_ids=(source_id,),
            )
            results[ts_code] = MarketProfileFacts(industry, None, (source,), (status,))
        return results

    def fetch_all_industries(
        self, *, checked_at: datetime | None = None,
    ) -> dict[str, MarketProfileFacts]:
        """Return the complete source-backed CSRC industry directory.

        This is intentionally used only by an explicit valuation refresh.  It
        gives every peer the same classification source, rather than treating
        a handful of ranking labels as a market-wide peer universe.
        """

        now = checked_at or datetime.now()
        try:
            client = self._client_or_import()
            login = client.login()
            if str(getattr(login, "error_code", "")) != "0":
                raise RuntimeError("login_failed")
            try:
                result = client.query_stock_industry()
                if str(getattr(result, "error_code", "")) != "0":
                    raise RuntimeError("request_failed")
                fields = list(result.fields)
                rows: dict[str, str] = {}
                while result.next():
                    record = dict(zip(fields, result.get_row_data()))
                    ts_code = _ts_code(record.get("code"))
                    industry = str(record.get("industry") or "").strip()
                    if ts_code and industry:
                        rows[ts_code] = industry
            finally:
                client.logout()
        except Exception:
            return {}

        results: dict[str, MarketProfileFacts] = {}
        for ts_code, industry_name in rows.items():
            source_id = f"baostock-peer-industry-{ts_code}-{now:%Y%m%d%H%M%S}"
            source = SourceReference(
                source_id=source_id, source_type="financial",
                title=f"Baostock 行业目录 {ts_code}", published_at=now,
                excerpt=(
                    f"行业={industry_name}；分类口径=证监会行业分类；"
                    "该字段用于同行估值分位的行业匹配。"
                ),
            )
            industry = IndustryProfile(
                ts_code=ts_code, industry_name=industry_name,
                industry_kind=_industry_kind(industry_name), source_id=source_id,
                updated_at=now,
            )
            status = SourceStatus(
                ts_code=ts_code, domain=FactDomain.INDUSTRY, provider="Baostock",
                endpoint="query_stock_industry_peer_universe",
                availability=FactAvailability.AVAILABLE, checked_at=now, as_of=now,
                source_ids=(source_id,),
            )
            results[ts_code] = MarketProfileFacts(industry, None, (source,), (status,))
        return results
