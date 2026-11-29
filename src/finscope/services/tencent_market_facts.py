"""Tencent public-quote fallback for raw, display-only A-share valuation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from urllib.request import urlopen

from finscope.models import SourceReference
from finscope.research import FactAvailability, FactDomain, SourceStatus, ValuationSnapshot
from finscope.research.risk_checks import VerifiedSecurityName
from finscope.services.akshare_market_facts import MarketProfileFacts


@dataclass(frozen=True, slots=True)
class TencentSecurityNameFacts:
    security_name: VerifiedSecurityName | None
    sources: tuple[SourceReference, ...]
    status: SourceStatus


class TencentMarketFactsProvider:
    """Fallback only: provides raw PE/PB, never industry percentile scoring."""

    def fetch_security_name(
        self, ts_code: str, *, checked_at: datetime | None = None,
    ) -> TencentSecurityNameFacts:
        """Use the public quote's exchange name only for the narrow ST check."""

        now = checked_at or datetime.now()
        prefix = "sh" if ts_code.endswith(".SH") else "sz"
        try:
            with urlopen(f"https://qt.gtimg.cn/q={prefix}{ts_code[:6]}", timeout=10) as response:
                fields = response.read().decode("gbk", errors="replace").split('"')[1].split("~")
            name = str(fields[1]).strip()
            code = str(fields[2]).strip()
            if not name or code != ts_code[:6]:
                raise ValueError("invalid_security_name")
        except Exception:
            return TencentSecurityNameFacts(
                None,
                (),
                SourceStatus(
                    ts_code=ts_code, domain=FactDomain.HARD_RISK, provider="Tencent",
                    endpoint="qt.gtimg.cn", availability=FactAvailability.UNAVAILABLE,
                    checked_at=now, error_code="request_failed",
                ),
            )
        source_id = f"tencent-security-name-{ts_code}-{now:%Y%m%d%H%M%S}"
        source = SourceReference(
            source_id=source_id, source_type="market", title=f"腾讯财经证券名称 {ts_code}",
            published_at=now,
            excerpt=f"证券名称={name}；仅用于截至 {now:%Y-%m-%d %H:%M} 的 ST/退市名称标识核查。",
        )
        return TencentSecurityNameFacts(
            VerifiedSecurityName(name=name, as_of=now, source_id=source_id),
            (source,),
            SourceStatus(
                ts_code=ts_code, domain=FactDomain.HARD_RISK, provider="Tencent",
                endpoint="qt.gtimg.cn", availability=FactAvailability.AVAILABLE,
                checked_at=now, as_of=now, source_ids=(source_id,),
            ),
        )

    def fetch_valuation(self, ts_code: str, *, checked_at: datetime | None = None) -> MarketProfileFacts:
        now = checked_at or datetime.now()
        prefix = 'sh' if ts_code.endswith('.SH') else 'sz'
        try:
            with urlopen(f'https://qt.gtimg.cn/q={prefix}{ts_code[:6]}', timeout=10) as response:
                text = response.read().decode('gbk', errors='replace')
            fields = text.split('"')[1].split('~')
            # Tencent quote protocol: 39=P/E(dynamic), 46=P/B(MRQ).
            # Index 45 is a different market statistic and must not be
            # labelled as PB; keeping this mapping explicit prevents a
            # plausible-looking but incorrect valuation multiple.
            raw_pe, raw_static_pe, raw_pb = float(fields[39]), float(fields[53]), float(fields[46])
            pe = raw_pe if raw_pe > 0 else None
            pb = raw_pb if raw_pb > 0 else None
            if pe is None and pb is None: raise ValueError('invalid_multiple')
        except Exception:
            return MarketProfileFacts(None, None, (), (SourceStatus(ts_code=ts_code, domain=FactDomain.VALUATION, provider='Tencent', endpoint='qt.gtimg.cn', availability=FactAvailability.UNAVAILABLE, checked_at=now, error_code='request_failed'),))
        source_id = f'tencent-valuation-{ts_code}-{now:%Y%m%d%H%M%S}'
        static_pe = raw_static_pe if raw_static_pe > 0 else None
        source = SourceReference(source_id=source_id, source_type='financial', title=f'腾讯财经原始估值 {ts_code}', published_at=now, excerpt=f'P/E(动)={pe if pe is not None else "亏损，不适用"}；P/E(静)={static_pe if static_pe is not None else "亏损，不适用"}；PB(MRQ)={pb if pb is not None else "未返回"}；公开行情备用源，仅展示，不计算行业估值分位。')
        valuation = ValuationSnapshot(
            ts_code=ts_code,
            as_of=now,
            source_ids=(source_id,),
            pe_ttm=pe,
            pb=pb,
            # Keep the provider's negative PE values for the display layer.
            # They mean loss-making / not applicable, not a missing response;
            # pe_ttm remains positive-only so it cannot affect scoring inputs.
            pe_dynamic=raw_pe,
            pe_static=raw_static_pe,
            pb_mrq=pb,
        )
        status = SourceStatus(ts_code=ts_code, domain=FactDomain.VALUATION, provider='Tencent', endpoint='qt.gtimg.cn', availability=FactAvailability.AVAILABLE, checked_at=now, as_of=now, source_ids=(source_id,))
        return MarketProfileFacts(None, valuation, (source,), (status,))
