"""Deterministic market evidence packets that give LLM agents useful context."""

from __future__ import annotations

from dataclasses import dataclass
from statistics import fmean

from finscope.data.models import DailyBar
from finscope.models import SourceReference, StockEvent


@dataclass(frozen=True, slots=True)
class MarketEvidencePacket:
    source: SourceReference
    metrics: dict[str, float | int | str]


def build_market_evidence_packet(
    event: StockEvent, bars: list[DailyBar]
) -> MarketEvidencePacket | None:
    """Derive an auditable quantitative snapshot from chronological daily bars."""

    ordered = sorted(bars, key=lambda item: item.traded_at)
    if len(ordered) < 2:
        return None
    latest, previous = ordered[-1], ordered[-2]
    closes = [item.close for item in ordered]
    volumes = [item.volume for item in ordered]
    lookback20 = ordered[-20:]
    previous_volumes = volumes[max(0, len(volumes) - 6):-1]
    change = (latest.close / previous.close - 1) if previous.close else 0.0
    metrics: dict[str, float | int | str] = {
        "latest_close": latest.close,
        "daily_change_percent": round(change * 100, 2),
        "ma5": round(fmean(closes[-5:]), 3),
        "ma20": round(fmean(closes[-20:]), 3),
        "latest_volume": latest.volume,
        "volume_ratio_5d": round(
            latest.volume / fmean(previous_volumes), 2
        ) if previous_volumes and fmean(previous_volumes) else 0.0,
        "high_20d": max(item.high for item in lookback20),
        "low_20d": min(item.low for item in lookback20),
        "return_20d_percent": round(
            (latest.close / lookback20[0].close - 1) * 100, 2
        ),
        "sample_days": len(ordered),
    }
    source_id = f"derived-market-{event.event_id}"
    excerpt = (
        f"基于 {len(ordered)} 个交易日日线计算：最新收盘 {metrics['latest_close']:g}，"
        f"单日涨跌 {metrics['daily_change_percent']:+.2f}%，"
        f"5日均线 {metrics['ma5']:g}，20日均线 {metrics['ma20']:g}，"
        f"量比（对前5日均量）{metrics['volume_ratio_5d']:g}，"
        f"20日区间 {metrics['low_20d']:g}–{metrics['high_20d']:g}，"
        f"20日涨跌 {metrics['return_20d_percent']:+.2f}%。"
        f"计算锚点：{ordered[0].source_id} 至 {latest.source_id}。"
    )
    source = SourceReference(
        source_id=source_id,
        source_type="market",
        title=f"量价证据包 {event.ts_code} · {latest.traded_at:%Y-%m-%d}",
        published_at=latest.traded_at,
        excerpt=excerpt,
    )
    return MarketEvidencePacket(source=source, metrics=metrics)
