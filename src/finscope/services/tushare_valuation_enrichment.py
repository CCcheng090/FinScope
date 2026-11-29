"""Auditable industry percentile enrichment for explicitly refreshed stocks.

Raw PE/PB values are display-only.  This module turns them into a scoring
input only when an explicitly refreshed Tushare market snapshot can be joined
to source-verified, cached industry profiles for at least ten exact-industry
peers.  It never guesses an industry from a watchlist label.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from math import isfinite
from typing import Any

from finscope.models import SourceReference
from finscope.research import (
    FactAvailability,
    FactDomain,
    IndustryProfile,
    SourceStatus,
    ValuationSnapshot,
)
from finscope.storage import SQLiteRepository


MIN_EFFECTIVE_PEERS = 10
PEER_METHOD = "tushare_daily_basic_exact_industry"
PEER_METHOD_VERSION = "v1"
PERCENTILE_FORMULA = "count(peer_value<=target_value)/effective_peer_count"


def _number(value: object) -> float | None:
    if value in (None, "", "-"):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


def _positive(value: object) -> float | None:
    parsed = _number(value)
    return parsed if parsed is not None and parsed > 0 else None


def _percentile(target: float, peers: list[float]) -> float | None:
    """Return the inclusive empirical percentile against effective peers.

    Formula: ``(count(peer <= target) / peer_count)``.  Ties therefore get
    the same transparent percentile, and the target itself is intentionally
    excluded from the denominator: the required ten observations are real
    *other* companies in the exact same verified industry.
    """

    if len(peers) < MIN_EFFECTIVE_PEERS:
        return None
    return sum(value <= target for value in peers) / len(peers)


@dataclass(frozen=True, slots=True)
class ValuationEnrichmentResult:
    snapshot: ValuationSnapshot | None
    source: SourceReference | None
    status: SourceStatus


class TushareValuationEnrichmentService:
    """Build one scoring-safe valuation snapshot from one Tushare universe call."""

    def __init__(self, repository: SQLiteRepository, *, client: Any) -> None:
        self.repository = repository
        self.client = client

    def enrich(self, ts_code: str, *, as_of: datetime, checked_at: datetime | None = None) -> ValuationEnrichmentResult:
        now = checked_at or datetime.now()
        peer_profiles = self._verified_peer_profiles()
        target_profile = next(
            (profile for profile in peer_profiles if profile.ts_code == ts_code), None
        )
        if (
            target_profile is None
            or not target_profile.source_verified
        ):
            return self._empty(ts_code, now, "verified_industry_missing")

        universe_client = hasattr(self.client, "fetch_rows")
        method = (
            str(getattr(self.client, "valuation_method", "eastmoney_clist_exact_industry"))
            if universe_client else PEER_METHOD
        )
        provider_name = (
            str(getattr(self.client, "provider_name", "Eastmoney"))
            if universe_client else "Tushare"
        )
        endpoint = (
            str(getattr(self.client, "valuation_endpoint", "clist_industry_percentile"))
            if universe_client else "daily_basic_industry_percentile"
        )
        try:
            if universe_client:
                rows = self.client.fetch_rows(as_of=as_of)
                eligible_dates = [datetime.strptime(str(row.get("trade_date")), "%Y%m%d") for row in rows if str(row.get("ts_code") or "") == ts_code and str(row.get("trade_date") or "").isdigit()]
                if not eligible_dates: return self._empty(ts_code, now, "latest_trade_date_missing")
                peer_as_of = max(item for item in eligible_dates if item.date() <= as_of.date())
                rows = [row for row in rows if str(row.get("trade_date")) == peer_as_of.strftime("%Y%m%d")]
            else:
                latest_rows = self.client.daily_basic(
                ts_code=ts_code,
                end_date=as_of.strftime("%Y%m%d"),
                fields="ts_code,trade_date,pe_ttm,pb",
            ).to_dict("records")
                eligible_dates = [
                datetime.strptime(str(row.get("trade_date")), "%Y%m%d")
                for row in latest_rows
                if str(row.get("ts_code") or "").strip() == ts_code
                and str(row.get("trade_date") or "").isdigit()
                and len(str(row.get("trade_date") or "")) == 8
                and datetime.strptime(str(row.get("trade_date")), "%Y%m%d").date() <= as_of.date()
            ]
                if not eligible_dates:
                    return self._empty(ts_code, now, "latest_trade_date_missing")
                peer_as_of = max(eligible_dates)
                rows = self.client.daily_basic(
                trade_date=peer_as_of.strftime("%Y%m%d"),
                fields="ts_code,trade_date,pe_ttm,pb",
                ).to_dict("records")
        except Exception:
            return ValuationEnrichmentResult(
                snapshot=None,
                source=None,
                status=SourceStatus(
                    ts_code=ts_code, domain=FactDomain.VALUATION, provider=provider_name,
                    endpoint=endpoint,
                    availability=FactAvailability.UNAVAILABLE, checked_at=now,
                    error_code="request_failed",
                ),
            )

        by_code = {str(item.get("ts_code") or "").strip(): item for item in rows}
        target = by_code.get(ts_code, {})
        target_pe, target_pb = _positive(target.get("pe_ttm")), _positive(target.get("pb"))
        exact_peer_profiles = sorted(
            (
                profile
                for profile in peer_profiles
                if profile.ts_code != ts_code and profile.industry_name == target_profile.industry_name
            ),
            key=lambda profile: profile.ts_code,
        )
        peer_rows = [by_code[profile.ts_code] for profile in exact_peer_profiles if profile.ts_code in by_code]
        pe_peers = [value for row in peer_rows if (value := _positive(row.get("pe_ttm"))) is not None]
        pb_peers = [value for row in peer_rows if (value := _positive(row.get("pb"))) is not None]
        pe_percentile = _percentile(target_pe, pe_peers) if target_pe is not None else None
        pb_percentile = _percentile(target_pb, pb_peers) if target_pb is not None else None
        if pe_percentile is None and pb_percentile is None:
            return self._empty(ts_code, now, "insufficient_verified_peers")

        evidence = {
            "schema": "finscope.valuation-peer-evidence.v1",
            "method": method,
            "method_version": PEER_METHOD_VERSION,
            "formula": PERCENTILE_FORMULA,
            "as_of": peer_as_of.strftime("%Y-%m-%d"),
            "industry_name": target_profile.industry_name,
            "target": {
                "ts_code": ts_code,
                "industry_source_id": target_profile.source_id,
                "pe_ttm": target_pe,
                "pb": target_pb,
            },
            "pe_peer_count": len(pe_peers),
            "pb_peer_count": len(pb_peers),
            "peers": [
                {
                    "ts_code": profile.ts_code,
                    "industry_source_id": profile.source_id,
                    "pe_ttm": _positive(by_code[profile.ts_code].get("pe_ttm")),
                    "pb": _positive(by_code[profile.ts_code].get("pb")),
                }
                for profile in exact_peer_profiles
                if profile.ts_code in by_code
            ],
        }
        evidence_json = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        source_id = f"{provider_name.lower()}-valuation-peer-evidence-{ts_code}-{sha256(evidence_json.encode()).hexdigest()}"
        source = SourceReference(
            source_id=source_id,
            source_type="financial",
            title=f"{provider_name} 同行业估值分位 {ts_code}",
            # The source ID hashes the canonical evidence.  Persisting its
            # actual trade date prevents a later refresh from rewriting the
            # same evidence record with a different wall-clock timestamp.
            published_at=peer_as_of,
            excerpt=evidence_json,
        )
        snapshot = ValuationSnapshot(
            ts_code=ts_code, as_of=peer_as_of, source_ids=(source_id,),
            pe_ttm=target_pe, pb=target_pb, industry_name=target_profile.industry_name,
            industry_pe_percentile=pe_percentile, industry_pb_percentile=pb_percentile,
            valuation_method=method, valuation_method_version=PEER_METHOD_VERSION,
            pe_peer_count=len(pe_peers), pb_peer_count=len(pb_peers),
            peer_evidence_source_id=source_id,
        )
        return ValuationEnrichmentResult(
            snapshot=snapshot,
            source=source,
            status=SourceStatus(
                ts_code=ts_code, domain=FactDomain.VALUATION, provider=provider_name,
                endpoint=endpoint, availability=FactAvailability.AVAILABLE,
                checked_at=now, as_of=peer_as_of, source_ids=(source_id,),
            ),
        )

    def _verified_peer_profiles(self) -> list[IndustryProfile]:
        """Prefer the canonical peer taxonomy, preserving legacy test adapters."""

        list_peer_profiles = getattr(
            self.repository, "list_verified_peer_industry_profiles", None
        )
        if list_peer_profiles is not None:
            profiles = list_peer_profiles()
            if profiles:
                return profiles
        return self.repository.list_verified_industry_profiles()

    @staticmethod
    def _empty(ts_code: str, checked_at: datetime, error_code: str) -> ValuationEnrichmentResult:
        return ValuationEnrichmentResult(
            snapshot=None,
            source=None,
            status=SourceStatus(
                ts_code=ts_code, domain=FactDomain.VALUATION, provider="Tushare",
                endpoint="daily_basic_industry_percentile", availability=FactAvailability.EMPTY,
                checked_at=checked_at, error_code=error_code,
            ),
        )
