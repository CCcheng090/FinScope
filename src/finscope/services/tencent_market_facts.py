"""Tencent public-quote fallback for raw A-share valuation, names, and dual-domain K-line."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time
import json
from urllib.request import Request, urlopen

from finscope.data.models import DailyBar
from finscope.models import SourceReference
from finscope.research import FactAvailability, FactDomain, SourceStatus, ValuationSnapshot
from finscope.research.risk_checks import VerifiedSecurityName
from finscope.services.akshare_market_facts import MarketProfileFacts


# Explicit A-share index prefix mapping prevents conflating Shanghai indices
# (e.g. 000001 上证指数, 000300 沪深300) with Shenzhen stocks (sz000001 平安银行).
A_SHARE_INDEX_PREFIX_MAP: dict[str, str] = {
    "000001": "sh",  # 上证指数
    "000016": "sh",  # 上证50
    "000300": "sh",  # 沪深300
    "000688": "sh",  # 科创50
    "000852": "sh",  # 中证1000
    "000905": "sh",  # 中证500
    "399001": "sz",  # 深证成指
    "399006": "sz",  # 创业板指
    "399905": "sz",  # 中证500(深)
    "899050": "bj",  # 北证50
}

# Dual-domain Tencent K-line endpoints mitigate WAF 501 / throttling on web.ifzq.gtimg.cn.
TENCENT_KLINE_ENDPOINTS: tuple[tuple[str, str], ...] = (
    ("web.ifzq.gtimg.cn", "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"),
    ("proxy.finance.qq.com/ifzqgtimg", "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get"),
)

_DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://gu.qq.com/",
}


def tencent_symbol_for(ts_code: str, *, is_index: bool = False) -> str:
    """Resolve a Tencent market symbol (e.g. ``sh600519``, ``bj830799``, ``sh000300``)."""

    cleaned = (ts_code or "").strip().upper()
    code, _, suffix = cleaned.partition(".")
    code6 = code[:6]
    if is_index and code6 in A_SHARE_INDEX_PREFIX_MAP:
        return f"{A_SHARE_INDEX_PREFIX_MAP[code6]}{code6}"
    if suffix in {"SH", "SZ", "BJ"}:
        return f"{suffix.lower()}{code6}"
    if code6.startswith(("6", "900")):
        return f"sh{code6}"
    if code6.startswith(("43", "83", "87", "88", "92")):
        return f"bj{code6}"
    return f"sz{code6}"


@dataclass(frozen=True, slots=True)
class TencentSecurityNameFacts:
    security_name: VerifiedSecurityName | None
    sources: tuple[SourceReference, ...]
    status: SourceStatus


@dataclass(frozen=True, slots=True)
class TencentDailyBarsResult:
    bars: tuple[DailyBar, ...]
    sources: tuple[SourceReference, ...]
    provider: str
    endpoint: str
    availability: FactAvailability
    checked_at: datetime
    as_of: datetime | None = None
    error_code: str | None = None


class TencentMarketFactsProvider:
    """Fallback only: provides raw PE/PB, verified names, and dual-domain daily K-lines."""

    def fetch_security_name(
        self, ts_code: str, *, checked_at: datetime | None = None,
    ) -> TencentSecurityNameFacts:
        """Use the public quote's exchange name only for the narrow ST check."""

        now = checked_at or datetime.now()
        sym = tencent_symbol_for(ts_code)
        try:
            with urlopen(f"https://qt.gtimg.cn/q={sym}", timeout=10) as response:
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
        sym = tencent_symbol_for(ts_code)
        try:
            with urlopen(f"https://qt.gtimg.cn/q={sym}", timeout=10) as response:
                text = response.read().decode("gbk", errors="replace")
            fields = text.split('"')[1].split("~")
            # Tencent quote protocol: 39=P/E(dynamic), 46=P/B(MRQ).
            # Index 45 is a different market statistic and must not be
            # labelled as PB; keeping this mapping explicit prevents a
            # plausible-looking but incorrect valuation multiple.
            raw_pe, raw_static_pe, raw_pb = float(fields[39]), float(fields[53]), float(fields[46])
            pe = raw_pe if raw_pe > 0 else None
            pb = raw_pb if raw_pb > 0 else None
            if pe is None and pb is None:
                raise ValueError("invalid_multiple")
        except Exception:
            return MarketProfileFacts(
                None,
                None,
                (),
                (
                    SourceStatus(
                        ts_code=ts_code,
                        domain=FactDomain.VALUATION,
                        provider="Tencent",
                        endpoint="qt.gtimg.cn",
                        availability=FactAvailability.UNAVAILABLE,
                        checked_at=now,
                        error_code="request_failed",
                    ),
                ),
            )
        source_id = f"tencent-valuation-{ts_code}-{now:%Y%m%d%H%M%S}"
        static_pe = raw_static_pe if raw_static_pe > 0 else None
        source = SourceReference(
            source_id=source_id,
            source_type="financial",
            title=f"腾讯财经原始估值 {ts_code}",
            published_at=now,
            excerpt=(
                f"P/E(动)={pe if pe is not None else '亏损，不适用'}；"
                f"P/E(静)={static_pe if static_pe is not None else '亏损，不适用'}；"
                f"PB(MRQ)={pb if pb is not None else '未返回'}；公开行情备用源，仅展示，不计算行业估值分位。"
            ),
        )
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
        status = SourceStatus(
            ts_code=ts_code,
            domain=FactDomain.VALUATION,
            provider="Tencent",
            endpoint="qt.gtimg.cn",
            availability=FactAvailability.AVAILABLE,
            checked_at=now,
            as_of=now,
            source_ids=(source_id,),
        )
        return MarketProfileFacts(None, valuation, (source,), (status,))

    def fetch_daily_bars(
        self,
        ts_code: str,
        *,
        count: int = 260,
        adjust: str = "qfq",
        is_index: bool = False,
        checked_at: datetime | None = None,
        timeout: float = 10.0,
    ) -> TencentDailyBarsResult:
        """Fetch daily bars with dual-domain WAF fallback (web.ifzq -> proxy.finance.qq)."""

        now = checked_at or datetime.now()
        sym = tencent_symbol_for(ts_code, is_index=is_index)
        adj_param = adjust if adjust in {"qfq", "hfq", ""} else "qfq"
        limit_n = max(1, min(640, int(count)))

        last_error = "request_failed"
        for endpoint_label, base_url in TENCENT_KLINE_ENDPOINTS:
            url = f"{base_url}?param={sym},day,,,{limit_n},{adj_param}"
            try:
                req = Request(url, headers=_DEFAULT_HEADERS)
                with urlopen(req, timeout=timeout) as response:
                    payload = json.loads(response.read().decode("utf-8", errors="replace"))
            except Exception:
                last_error = f"{endpoint_label}:request_failed"
                continue

            if not isinstance(payload, dict):
                last_error = f"{endpoint_label}:invalid_payload"
                continue
            sym_node = (payload.get("data") or {}).get(sym)
            if not isinstance(sym_node, dict):
                last_error = f"{endpoint_label}:missing_symbol"
                continue
            raw_rows = (
                sym_node.get(f"{adj_param}day")
                or sym_node.get("qfqday")
                or sym_node.get("day")
                or []
            )
            if not isinstance(raw_rows, list) or not raw_rows:
                last_error = f"{endpoint_label}:empty_rows"
                continue

            bars: list[DailyBar] = []
            sources: list[SourceReference] = []
            for row in raw_rows:
                if not isinstance(row, (list, tuple)) or len(row) < 6:
                    continue
                try:
                    traded_date = datetime.strptime(str(row[0])[:10], "%Y-%m-%d").date()
                    traded_at = datetime.combine(traded_date, time.min)
                    # Tencent K-line row layout: [date, open, close, high, low, volume_lots, ...]
                    open_p = float(row[1])
                    close_p = float(row[2])
                    high_p = float(row[3])
                    low_p = float(row[4])
                    volume_lots = max(0.0, float(row[5]))
                    if min(open_p, close_p, high_p, low_p) <= 0:
                        continue
                    date_token = traded_at.strftime("%Y%m%d")
                    source_id = f"tencent-daily-{ts_code}-{date_token}"
                    bar = DailyBar(
                        ts_code=ts_code,
                        traded_at=traded_at,
                        open=open_p,
                        high=high_p,
                        low=low_p,
                        close=close_p,
                        volume=volume_lots,
                        source_id=source_id,
                    )
                except Exception:
                    continue
                bars.append(bar)
                sources.append(
                    SourceReference(
                        source_id=source_id,
                        source_type="market",
                        title=f"腾讯财经日线行情 {ts_code} · {date_token}",
                        published_at=traded_at,
                        excerpt=(
                            f"接口={endpoint_label}；开盘 {open_p:g}，最高 {high_p:g}，"
                            f"最低 {low_p:g}，收盘 {close_p:g}，成交量 {volume_lots:g} 手。"
                        ),
                    )
                )

            if bars:
                bars.sort(key=lambda item: item.traded_at)
                as_of = bars[-1].traded_at
                return TencentDailyBarsResult(
                    bars=tuple(bars),
                    sources=tuple(sources),
                    provider="Tencent",
                    endpoint=endpoint_label,
                    availability=FactAvailability.AVAILABLE,
                    checked_at=now,
                    as_of=as_of,
                )

            last_error = f"{endpoint_label}:no_valid_bars"

        return TencentDailyBarsResult(
            bars=(),
            sources=(),
            provider="Tencent",
            endpoint="web.ifzq.gtimg.cn|proxy.finance.qq.com",
            availability=FactAvailability.UNAVAILABLE,
            checked_at=now,
            error_code=last_error,
        )
