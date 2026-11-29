"""Prepare a bounded, source-verified peer-industry universe for P2 valuation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from typing import Any

from finscope.models import SourceReference
from finscope.research import FactAvailability, FactDomain, IndustryKind, IndustryProfile, SourceStatus


MAX_INDUSTRY_UNIVERSE_PROFILES = 500


def _industry_kind(name: str) -> IndustryKind:
    financial_markers = ("银行", "证券", "券商", "保险", "多元金融", "金融服务", "信托", "期货")
    return IndustryKind.FINANCIAL if any(marker in name for marker in financial_markers) else IndustryKind.NON_FINANCIAL


@dataclass(frozen=True, slots=True)
class PeerIndustryPreparationResult:
    profiles: tuple[IndustryProfile, ...]
    source: SourceReference | None
    status: SourceStatus


class TusharePeerIndustryPreparationService:
    """Read one Tushare industry directory and retain a bounded exact peer set."""

    def __init__(self, *, client: Any, maximum_profiles: int = MAX_INDUSTRY_UNIVERSE_PROFILES) -> None:
        self.client = client
        self.maximum_profiles = maximum_profiles

    def prepare(self, ts_code: str, *, checked_at: datetime | None = None) -> PeerIndustryPreparationResult:
        now = checked_at or datetime.now()
        try:
            rows = self.client.stock_basic(
                exchange="", list_status="L", fields="ts_code,industry",
            ).to_dict("records")
        except Exception:
            return self._result(ts_code, now, FactAvailability.UNAVAILABLE, "request_failed")
        industry_by_code = {
            str(row.get("ts_code") or "").strip(): str(row.get("industry") or "").strip()
            for row in rows
        }
        industry_name = industry_by_code.get(ts_code, "")
        if not industry_name:
            return self._result(ts_code, now, FactAvailability.EMPTY, "target_industry_missing")
        peer_codes = sorted(code for code, value in industry_by_code.items() if value == industry_name)
        # The target is always retained and the rest are stable lexical order.
        ordered_codes = [ts_code, *(code for code in peer_codes if code != ts_code)][:self.maximum_profiles]
        evidence = {
            "schema": "finscope.peer-industry-universe.v1",
            "provider": "Tushare",
            "endpoint": "stock_basic",
            "target_ts_code": ts_code,
            "industry_name": industry_name,
            "prepared_at": now.isoformat(),
            "profiles": ordered_codes,
        }
        excerpt = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        source_id = f"tushare-peer-industry-universe-{ts_code}-{sha256(excerpt.encode()).hexdigest()}"
        source = SourceReference(
            source_id=source_id,
            source_type="financial",
            title=f"Tushare 同行业资料池 {ts_code}",
            published_at=now,
            excerpt=excerpt,
        )
        profiles = tuple(
            IndustryProfile(
                ts_code=code,
                industry_name=industry_name,
                industry_kind=_industry_kind(industry_name),
                source_id=source_id,
                updated_at=now,
            )
            for code in ordered_codes
        )
        return PeerIndustryPreparationResult(
            profiles=profiles,
            source=source,
            status=SourceStatus(
                ts_code=ts_code,
                domain=FactDomain.INDUSTRY,
                provider="Tushare",
                endpoint="stock_basic_peer_universe",
                availability=FactAvailability.AVAILABLE,
                checked_at=now,
                as_of=now,
                source_ids=(source_id,),
            ),
        )

    @staticmethod
    def _result(
        ts_code: str, checked_at: datetime, availability: FactAvailability, error_code: str,
    ) -> PeerIndustryPreparationResult:
        return PeerIndustryPreparationResult(
            profiles=(),
            source=None,
            status=SourceStatus(
                ts_code=ts_code,
                domain=FactDomain.INDUSTRY,
                provider="Tushare",
                endpoint="stock_basic_peer_universe",
                availability=availability,
                checked_at=checked_at,
                error_code=error_code,
            ),
        )
