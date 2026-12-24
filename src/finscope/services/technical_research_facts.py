"""Deterministic technical facts derived only from cached daily bars.

This module intentionally has no provider imports.  It prepares auditable
numeric inputs for research while keeping market-data retrieval separate.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from math import isfinite
from typing import Any, Protocol, Sequence

from finscope.data import DailyBar
from finscope.models import SourceReference
from finscope.research.a_share_rules import compute_bar_risk_and_position_metrics


@dataclass(frozen=True)
class MovingAverageFacts:
    ma5: float | None
    ma20: float | None
    ma60: float | None


@dataclass(frozen=True)
class CloseVsMovingAverageFacts:
    ma5: str = "未覆盖"
    ma20: str = "未覆盖"
    ma60: str = "未覆盖"


@dataclass(frozen=True)
class MacdFacts:
    """MACD values calculated with the conventional 12/26/9 EMA parameters."""

    dif: float | None
    dea: float | None
    histogram: float | None
    cross: str = "未覆盖"
    histogram_trend: str = "未覆盖"


@dataclass(frozen=True)
class VolumeFacts:
    latest_volume: float | None
    average_volume_5d: float | None
    average_volume_20d: float | None
    volume_ratio_5d: float | None
    volume_change_5d: float | None = None


@dataclass(frozen=True)
class MoneyFlowFacts:
    """Provider-backed money-flow facts, never inferred from volume."""

    coverage: str = "未覆盖"
    provider: str | None = None
    as_of: datetime | None = None
    unit: str | None = None
    main_net_inflow: float | None = None
    main_net_inflow_5d: float | None = None
    large_order_net_inflow: float | None = None
    extra_large_order_net_inflow: float | None = None
    source_id: str | None = None
    data_gap: str | None = None


@dataclass(frozen=True)
class MoneyFlowCollection:
    """A normalized, source-auditable result from exactly one provider.

    This contract has no network behavior: callers explicitly inject provider
    adapters.  Therefore simply building or reading a technical snapshot can
    never contact a data source.
    """

    coverage: str
    provider: str | None
    endpoint: str | None
    checked_at: datetime
    as_of: datetime | None
    unit: str | None
    main_net_inflow: float | None
    main_net_inflow_5d: float | None = None
    large_order_net_inflow: float | None = None
    extra_large_order_net_inflow: float | None = None
    source: SourceReference | None = None
    data_gap: str | None = None

    @classmethod
    def available(
        cls, *, ts_code: str, provider: str, endpoint: str, as_of: datetime,
        unit: str, main_net_inflow: float, field_semantics: str,
        main_net_inflow_5d: float | None = None,
        large_order_net_inflow: float | None = None,
        extra_large_order_net_inflow: float | None = None,
        data_gap: str | None = None,
        checked_at: datetime | None = None,
    ) -> "MoneyFlowCollection":
        now = checked_at or as_of
        provider_key = provider.lower()
        five_day_text = (
            f"{main_net_inflow_5d:g}"
            if main_net_inflow_5d is not None
            else "数据不足"
        )
        flow_label = "净流入金额" if provider == "Tushare" else "主力净流入"
        source = SourceReference(
            source_id=f"{provider_key}-moneyflow-{ts_code}-{as_of:%Y%m%d}",
            source_type="market",
            title=f"{provider} 个股资金流 {ts_code} · {as_of:%Y-%m-%d}",
            published_at=as_of,
            excerpt=(
                f"Provider={provider}；接口={endpoint}；数据日期={as_of:%Y-%m-%d}；"
                f"单位={unit}；字段口径={field_semantics}；{flow_label}={main_net_inflow:g}；"
                f"近5交易日{flow_label}累计={five_day_text}。"
            ),
        )
        return cls(
            coverage="可用", provider=provider, endpoint=endpoint, checked_at=now,
            as_of=as_of, unit=unit, main_net_inflow=main_net_inflow,
            main_net_inflow_5d=main_net_inflow_5d,
            large_order_net_inflow=large_order_net_inflow,
            extra_large_order_net_inflow=extra_large_order_net_inflow, source=source,
            data_gap=data_gap,
        )

    @classmethod
    def uncovered(cls, ts_code: str, checked_at: datetime, reason: str) -> "MoneyFlowCollection":
        return cls(
            coverage="未覆盖", provider=None, endpoint=None, checked_at=checked_at,
            as_of=None, unit=None, main_net_inflow=None, data_gap=reason,
        )

    def as_facts(self) -> MoneyFlowFacts:
        return MoneyFlowFacts(
            coverage=self.coverage, provider=self.provider, as_of=self.as_of, unit=self.unit,
            main_net_inflow=self.main_net_inflow, main_net_inflow_5d=self.main_net_inflow_5d,
            large_order_net_inflow=self.large_order_net_inflow,
            extra_large_order_net_inflow=self.extra_large_order_net_inflow,
            source_id=self.source.source_id if self.source else None, data_gap=self.data_gap,
        )


class MoneyFlowProvider(Protocol):
    def fetch(self, ts_code: str, *, checked_at: datetime) -> MoneyFlowCollection: ...


def _to_records(value: Any) -> list[dict[str, Any]]:
    if hasattr(value, "to_dict"):
        value = value.to_dict("records")
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _number(value: object) -> float | None:
    if value in (None, "", "-"):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


def _date(value: object) -> datetime | None:
    for pattern in ("%Y%m%d", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(value), pattern)
        except (TypeError, ValueError):
            pass
    return None


class TushareMoneyFlowAdapter:
    """Map documented Tushare ``moneyflow`` amount fields (unit: 万元)."""

    def __init__(self, *, client: Any) -> None:
        self.client = client

    def fetch(self, ts_code: str, *, checked_at: datetime) -> MoneyFlowCollection:
        try:
            rows = _to_records(self.client.moneyflow(
                ts_code=ts_code, start_date=(checked_at - timedelta(days=30)).strftime("%Y%m%d"),
                end_date=checked_at.strftime("%Y%m%d"),
                fields=("ts_code,trade_date,buy_lg_amount,sell_lg_amount,"
                        "buy_elg_amount,sell_elg_amount,net_mf_amount"),
            ))
        except Exception:
            return MoneyFlowCollection.uncovered(ts_code, checked_at, "Tushare 资金流来源不可用")
        candidates = [row for row in rows if _date(row.get("trade_date")) and _date(row.get("trade_date")) <= checked_at]
        if not candidates:
            return MoneyFlowCollection.uncovered(ts_code, checked_at, "Tushare 资金流数据未返回")
        candidates.sort(key=lambda item: _date(item.get("trade_date")) or datetime.min)
        row = candidates[-1]
        as_of = _date(row.get("trade_date"))
        buy_lg, sell_lg = _number(row.get("buy_lg_amount")), _number(row.get("sell_lg_amount"))
        buy_elg, sell_elg = _number(row.get("buy_elg_amount")), _number(row.get("sell_elg_amount"))
        net_mf_amount = _number(row.get("net_mf_amount"))
        if as_of is None or net_mf_amount is None:
            return MoneyFlowCollection.uncovered(ts_code, checked_at, "Tushare 资金流字段不完整")
        five_day_values = [_number(item.get("net_mf_amount")) for item in candidates[-5:]]
        five_day_sum = sum(five_day_values) if len(five_day_values) == 5 and all(value is not None for value in five_day_values) else None
        return MoneyFlowCollection.available(
            ts_code=ts_code, provider="Tushare", endpoint="moneyflow", as_of=as_of,
            unit="万元", main_net_inflow=net_mf_amount, main_net_inflow_5d=five_day_sum,
            large_order_net_inflow=(buy_lg - sell_lg) if None not in (buy_lg, sell_lg) else None,
            extra_large_order_net_inflow=(buy_elg - sell_elg) if None not in (buy_elg, sell_elg) else None,
            field_semantics="net_mf_amount（净流入金额）", checked_at=checked_at,
            data_gap="Tushare 近5交易日资金流数据不足" if five_day_sum is None else None,
        )


class AKShareMoneyFlowAdapter:
    """Map AKShare's documented Eastmoney individual-fund-flow net amounts."""

    def __init__(self, *, client: Any) -> None:
        self.client = client

    def fetch(self, ts_code: str, *, checked_at: datetime) -> MoneyFlowCollection:
        code, exchange = ts_code.split(".", 1)
        endpoint = "stock_individual_fund_flow"
        try:
            hist_em = getattr(self.client, "stock_fund_flow_individual_hist_em", None)
            if callable(hist_em):
                endpoint = "stock_fund_flow_individual_hist_em"
                rows = _to_records(hist_em(symbol=code, market=exchange.lower()))
            else:
                rows = _to_records(self.client.stock_individual_fund_flow(
                    stock=code, market=exchange.lower(),
                ))
        except Exception:
            return MoneyFlowCollection.uncovered(ts_code, checked_at, "AKShare 资金流来源不可用")
        candidates = [row for row in rows if _date(row.get("日期")) and _date(row.get("日期")) <= checked_at]
        if not candidates:
            return MoneyFlowCollection.uncovered(ts_code, checked_at, "AKShare 资金流数据未返回")
        candidates.sort(key=lambda item: _date(item.get("日期")) or datetime.min)
        row = candidates[-1]
        as_of = _date(row.get("日期"))
        main = _number(row.get("主力净流入-净额"))
        if as_of is None or main is None:
            return MoneyFlowCollection.uncovered(ts_code, checked_at, "AKShare 主力净流入字段不完整")
        five_day_values = [_number(item.get("主力净流入-净额")) for item in candidates[-5:]]
        five_day_sum = sum(five_day_values) if len(five_day_values) == 5 and all(value is not None for value in five_day_values) else None
        return MoneyFlowCollection.available(
            ts_code=ts_code, provider="AKShare", endpoint=endpoint,
            as_of=as_of, unit="元", main_net_inflow=main, main_net_inflow_5d=five_day_sum,
            large_order_net_inflow=_number(row.get("大单净流入-净额")),
            extra_large_order_net_inflow=_number(row.get("超大单净流入-净额")),
            field_semantics="主力净流入-净额", checked_at=checked_at,
            data_gap="AKShare 近5交易日资金流数据不足" if five_day_sum is None else None,
        )


class SinaMoneyFlowAdapter:
    """Public Sina Finance daily money-flow fallback (unit: 元).

    Uses ``MoneyFlow.ssl_qsfx_zjlrqs`` (daily net main flow + extra-large order
    net flow, 5-10 trading days) and optionally enriches the latest session's
    large-order breakdown from ``MoneyFlow.ssi_ssfx_flzjtj``.
    """

    def __init__(self, *, json_get: Any | None = None) -> None:
        self._json_get = json_get

    @staticmethod
    def _sina_symbol(ts_code: str) -> str | None:
        if "." not in ts_code:
            return None
        code, exchange = ts_code.split(".", 1)
        ex = exchange.lower()
        if ex not in {"sh", "sz", "bj"} or len(code) != 6 or not code.isdigit():
            return None
        return f"{ex}{code}"

    def _fetch_json(self, url: str) -> Any:
        if self._json_get is not None:
            return self._json_get(url)
        from finscope.services.http_resilience import fetch_json_resilient

        return fetch_json_resilient(
            url,
            referer="https://finance.sina.com.cn/",
            timeout=6.0,
            retries=1,
        )

    def fetch(self, ts_code: str, *, checked_at: datetime) -> MoneyFlowCollection:
        sym = self._sina_symbol(ts_code)
        if not sym:
            return MoneyFlowCollection.uncovered(ts_code, checked_at, "新浪资金流代码格式不支持")
        base = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
        try:
            raw = self._fetch_json(
                f"{base}MoneyFlow.ssl_qsfx_zjlrqs?page=1&num=10&sort=opendate&asc=0&daima={sym}"
            )
            rows = _to_records(raw)
        except Exception:
            return MoneyFlowCollection.uncovered(ts_code, checked_at, "新浪资金流来源不可用")

        candidates = [
            row for row in rows
            if (dt := _date(row.get("opendate"))) is not None and dt <= checked_at
        ]
        if not candidates:
            return MoneyFlowCollection.uncovered(ts_code, checked_at, "新浪资金流数据未返回")
        candidates.sort(key=lambda item: _date(item.get("opendate")) or datetime.min)
        row = candidates[-1]
        as_of = _date(row.get("opendate"))
        main = _number(row.get("netamount"))
        if as_of is None or main is None:
            return MoneyFlowCollection.uncovered(ts_code, checked_at, "新浪主力净流入字段不完整")

        five_day_values = [_number(item.get("netamount")) for item in candidates[-5:]]
        five_day_sum = (
            sum(five_day_values)
            if len(five_day_values) == 5 and all(v is not None for v in five_day_values)
            else None
        )
        extra_large = _number(row.get("r0_net"))
        large: float | None = None
        try:
            tier = self._fetch_json(f"{base}MoneyFlow.ssi_ssfx_flzjtj?daima={sym}")
            if isinstance(tier, dict):
                r1_in, r1_out = _number(tier.get("r1_in")), _number(tier.get("r1_out"))
                if r1_in is not None and r1_out is not None:
                    large = r1_in - r1_out
                r0_in, r0_out = _number(tier.get("r0_in")), _number(tier.get("r0_out"))
                if extra_large is None and r0_in is not None and r0_out is not None:
                    extra_large = r0_in - r0_out
        except Exception:
            pass

        return MoneyFlowCollection.available(
            ts_code=ts_code,
            provider="Sina",
            endpoint="MoneyFlow.ssl_qsfx_zjlrqs",
            as_of=as_of,
            unit="元",
            main_net_inflow=main,
            main_net_inflow_5d=five_day_sum,
            large_order_net_inflow=large,
            extra_large_order_net_inflow=extra_large,
            field_semantics="netamount（新浪主力净流入，元）",
            checked_at=checked_at,
            data_gap="新浪近5交易日资金流数据不足" if five_day_sum is None else None,
        )


def collect_money_flow(
    ts_code: str, *, tushare: MoneyFlowProvider | None, akshare: MoneyFlowProvider | None,
    checked_at: datetime, reference_as_of: datetime | None = None, max_age_days: int = 5,
    extra_providers: Sequence[MoneyFlowProvider] = (),
) -> MoneyFlowCollection:
    """Try the explicit Tushare→AKShare→extra fallback chain without inventing neutral data."""

    failures: list[str] = []
    for provider in (tushare, akshare, *extra_providers):
        if provider is None:
            continue
        try:
            result = provider.fetch(ts_code, checked_at=checked_at)
        except Exception:
            failures.append(type(provider).__name__)
            continue
        stale = (
            reference_as_of is not None and result.as_of is not None
            and (reference_as_of.date() - result.as_of.date()).days > max_age_days
        )
        future = (
            reference_as_of is not None and result.as_of is not None
            and result.as_of.date() > reference_as_of.date()
        )
        if future:
            failures.append(f"{result.provider or '资金流'}数据晚于缓存日线")
            continue
        if stale:
            failures.append(f"{result.provider or '资金流'}数据时效不足")
            continue
        if result.coverage == "可用" and result.source is not None and result.main_net_inflow is not None:
            return result
        if result.data_gap:
            failures.append(result.data_gap)
    reason = "资金流来源不可用" if not failures else "资金流来源不可用：" + "；".join(failures)
    return MoneyFlowCollection.uncovered(ts_code, checked_at, reason)


@dataclass(frozen=True)
class TechnicalCoverageFacts:
    daily_bars: str
    moving_averages: str
    macd: str
    volume: str
    money_flow: str
    daily_bars_reason: str | None = None
    moving_averages_reason: str | None = None
    macd_reason: str | None = None
    volume_reason: str | None = None
    money_flow_reason: str | None = None


@dataclass(frozen=True)
class PositionLiquidityFacts:
    """Verified liquidity (<2亿 trap), 120d zone, 5d gain, and exact next-day limits."""

    avg_amount_20d_yuan: float | None = None
    low_liquidity_2e: bool | None = None
    chg_5d_pct: float | None = None
    zone_window_bars: int = 0
    zone_120d: float | None = None
    chase_high_warning: bool | None = None
    next_limit_up: float | None = None
    next_limit_down: float | None = None
    limit_ratio: float | None = None


@dataclass(frozen=True)
class HistoricalRiskFacts:
    """4-tier historical volatility & drawdown profile from cached daily bars."""

    window_bars: int = 0
    ann_vol_pct: float | None = None
    max_drawdown_pct: float | None = None
    worst_5d_pct: float | None = None
    worst_20d_pct: float | None = None


@dataclass(frozen=True)
class TechnicalSnapshot:
    as_of: datetime | None
    bar_count: int
    daily_source_ids: tuple[str, ...]
    moving_averages: MovingAverageFacts
    close_vs_ma: CloseVsMovingAverageFacts
    ma_arrangement: str
    macd: MacdFacts
    volume: VolumeFacts
    money_flow: MoneyFlowFacts
    coverage: TechnicalCoverageFacts
    data_gaps: tuple[str, ...]
    position_liquidity: PositionLiquidityFacts = field(default_factory=PositionLiquidityFacts)
    historical_risk: HistoricalRiskFacts = field(default_factory=HistoricalRiskFacts)


@dataclass(frozen=True)
class TechnicalResearchEvidence:
    """Frozen supplemental evidence for one research run.

    This object is deliberately provider-free: an action may construct it
    after an explicit refresh, but reading it cannot fetch, recalculate, or
    overwrite a deterministic scorecard.  The derived technical source is
    always included; an independently provider-backed money-flow source is
    included only when it is available and source-resolvable.
    """

    snapshot: TechnicalSnapshot
    technical_source: SourceReference
    daily_sources: tuple[SourceReference, ...] = ()
    money_flow_source: SourceReference | None = None
    data_gaps: tuple[str, ...] = ()

    @property
    def sources(self) -> tuple[SourceReference, ...]:
        """Return stable, de-duplicated snapshot sources in citation order."""

        sources = (self.technical_source, *self.daily_sources, self.money_flow_source)
        seen: set[str] = set()
        return tuple(
            source for source in sources
            if source is not None and not (source.source_id in seen or seen.add(source.source_id))
        )

    @property
    def source_ids(self) -> tuple[str, ...]:
        return tuple(source.source_id for source in self.sources)

    @property
    def all_data_gaps(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((*self.snapshot.data_gaps, *self.data_gaps)))

    @property
    def archival_snapshot_json(self) -> str:
        """JSON-ready immutable facts carried in the existing run input snapshot."""

        return json.dumps(asdict(self.snapshot), ensure_ascii=False, default=lambda value: value.isoformat())

    @property
    def supplemental_source_ids_by_agent(self) -> dict[str, tuple[str, ...]]:
        """Only the technical specialist gains extra raw technical evidence.

        Debate and manager roles use the complete frozen boundary by design;
        they do not require a special per-role grant.
        """

        return {"technical_analyst": self.source_ids}


def _technical_snapshot_source(ts_code: str, snapshot: TechnicalSnapshot) -> SourceReference:
    """Render fixed numeric facts once, without asking a model to calculate them."""

    as_of = snapshot.as_of
    source_date = as_of or datetime.min
    as_of_text = as_of.strftime("%Y-%m-%d") if as_of else "未覆盖"
    money = snapshot.money_flow
    flow_label = "主力净流入" if money.provider in {"AKShare", "Sina"} else "净流入金额"
    def number(value: float | None) -> str:
        return f"{value:g}" if value is not None else "未覆盖"
    def pct(value: float | None) -> str:
        return f"{value:g}%" if value is not None else "未覆盖"
    def flag(value: bool | None) -> str:
        if value is None:
            return "未覆盖"
        return "是" if value else "否"

    pos = snapshot.position_liquidity
    risk = snapshot.historical_risk
    amount_yi_text = (
        f"{pos.avg_amount_20d_yuan / 1e8:.2f}亿元"
        if pos.avg_amount_20d_yuan is not None
        else "未覆盖"
    )
    zone_label = f"近{pos.zone_window_bars}日价格区间分位" if pos.zone_window_bars else "近120日价格区间分位"
    limit_text = (
        f"±{int(round(pos.limit_ratio * 100))}%涨停{pos.next_limit_up:.2f}/跌停{pos.next_limit_down:.2f}"
        if None not in (pos.next_limit_up, pos.next_limit_down, pos.limit_ratio)
        else "未覆盖"
    )
    return SourceReference(
        source_id=f"technical-snapshot-{ts_code}-{source_date:%Y%m%d%H%M%S}",
        source_type="market",
        title=f"缓存日线技术指标 {ts_code} · {as_of:%Y-%m-%d}" if as_of else f"缓存日线技术指标 {ts_code} · 未覆盖",
        published_at=source_date,
        excerpt=(
            f"数据时间={as_of_text}；日线根数={snapshot.bar_count}；"
            f"MA5={number(snapshot.moving_averages.ma5)}；MA20={number(snapshot.moving_averages.ma20)}；"
            f"MA60={number(snapshot.moving_averages.ma60)}；MACD DIF={number(snapshot.macd.dif)}；"
            f"DEA={number(snapshot.macd.dea)}；柱值={number(snapshot.macd.histogram)}；"
            f"最新成交量={number(snapshot.volume.latest_volume)}手；"
            f"5日均量={number(snapshot.volume.average_volume_5d)}手；"
            f"20日均量={number(snapshot.volume.average_volume_20d)}手；"
            f"量比(最新/前5日均量)={number(snapshot.volume.volume_ratio_5d)}；"
            f"20日估算日均成交额={amount_yi_text}（低于2亿流动性预警={flag(pos.low_liquidity_2e)}）；"
            f"近5日涨跌幅={pct(pos.chg_5d_pct)}；{zone_label}={number(pos.zone_120d)}"
            f"（追高过热预警={flag(pos.chase_high_warning)}）；"
            f"四层历史回撤(近{risk.window_bars}日)=年化波动率{pct(risk.ann_vol_pct)}、"
            f"最大回撤{pct(risk.max_drawdown_pct)}、最差5日{pct(risk.worst_5d_pct)}、"
            f"最差20日{pct(risk.worst_20d_pct)}；次日精确涨跌停参考={limit_text}；"
            f"覆盖状态=日线:{snapshot.coverage.daily_bars}、均线:{snapshot.coverage.moving_averages}、"
            f"MACD:{snapshot.coverage.macd}、成交量:{snapshot.coverage.volume}、资金流:{snapshot.coverage.money_flow}；"
            f"资金流覆盖={money.coverage}；资金流来源={money.provider or '未覆盖'}；{flow_label}={number(money.main_net_inflow)}"
            f"{money.unit or ''}；近5日{flow_label}累计={number(money.main_net_inflow_5d)}"
            f"{money.unit or ''}；数据缺口={'；'.join(snapshot.data_gaps) or '无'}。"
        ),
    )


def build_technical_research_evidence(
    ts_code: str,
    bars: Sequence[DailyBar],
    *,
    money_flow: MoneyFlowCollection | None = None,
    daily_sources: Sequence[SourceReference] = (),
    unresolved_daily_source_ids: Sequence[str] = (),
    security_name: str | None = None,
) -> TechnicalResearchEvidence:
    """Freeze cache-derived indicators and optional provider flow for one brief.

    The caller owns provider collection.  This builder remains deterministic and
    safely represents a provider failure as a gap rather than a neutral flow.
    """

    snapshot = build_technical_snapshot(
        bars, money_flow=money_flow, ts_code=ts_code, security_name=security_name,
    )
    return TechnicalResearchEvidence(
        snapshot=snapshot,
        technical_source=_technical_snapshot_source(ts_code, snapshot),
        daily_sources=tuple(daily_sources),
        money_flow_source=money_flow.source if money_flow is not None else None,
        data_gaps=tuple(dict.fromkeys(
            (*((money_flow.data_gap,) if money_flow and money_flow.data_gap else ()),
             *(f"技术指标日线来源不可解析：{source_id}" for source_id in unresolved_daily_source_ids))
        )),
    )


def _mean(values: Sequence[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _trailing_mean(values: Sequence[float], window: int) -> float | None:
    if len(values) < window:
        return None
    return _mean(values[-window:])


def _ema(values: Sequence[float], period: int) -> list[float]:
    """Return an EMA series seeded from the first available observation."""

    if not values:
        return []
    multiplier = 2.0 / (period + 1.0)
    result = [values[0]]
    for value in values[1:]:
        result.append((value - result[-1]) * multiplier + result[-1])
    return result


def _macd(closes: Sequence[float]) -> MacdFacts:
    # A 60-bar cache is the minimum audit window agreed for this project.  It
    # avoids presenting a warm-up-sensitive MACD from a short partial series.
    if len(closes) < 60:
        return MacdFacts(dif=None, dea=None, histogram=None)
    fast = _ema(closes, 12)
    slow = _ema(closes, 26)
    dif_series = [fast_value - slow_value for fast_value, slow_value in zip(fast, slow)]
    dea_series = _ema(dif_series, 9)
    dif = dif_series[-1]
    dea = dea_series[-1]
    histogram = (dif - dea) * 2.0
    previous_dif, previous_dea = dif_series[-2], dea_series[-2]
    previous_histogram = (previous_dif - previous_dea) * 2.0
    cross = (
        "金叉" if previous_dif <= previous_dea and dif > dea else
        "死叉" if previous_dif >= previous_dea and dif < dea else "未发生交叉"
    )
    trend = "放大" if abs(histogram) > abs(previous_histogram) else "缩小" if abs(histogram) < abs(previous_histogram) else "持平"
    return MacdFacts(dif=dif, dea=dea, histogram=histogram, cross=cross, histogram_trend=trend)


def build_technical_snapshot(
    bars: Sequence[DailyBar],
    *,
    money_flow: MoneyFlowCollection | None = None,
    ts_code: str | None = None,
    security_name: str | None = None,
) -> TechnicalSnapshot:
    """Build immutable, reproducible technical facts from cached daily bars.

    ``bars`` may be supplied in any order.  No missing value is inferred: a
    metric requiring an unavailable window remains ``None`` and is disclosed
    through ``data_gaps``.
    """

    ordered = tuple(sorted(bars, key=lambda bar: bar.traded_at))
    closes = tuple(bar.close for bar in ordered)
    volumes = tuple(bar.volume for bar in ordered)
    gaps: list[str] = []

    if len(ordered) < 5:
        gaps.append("日线不足5根")
    if len(ordered) < 20:
        gaps.append("日线不足20根")
    if len(ordered) < 60:
        gaps.append("日线不足60根")

    latest_volume = volumes[-1] if volumes else None
    previous_five_average = _mean(volumes[-6:-1]) if len(volumes) >= 6 else None
    volume_ratio = (
        latest_volume / previous_five_average
        if latest_volume is not None and previous_five_average not in (None, 0.0)
        else None
    )
    last_five_average = _trailing_mean(volumes, 5)
    prior_five_average = _mean(volumes[-10:-5]) if len(volumes) >= 10 else None
    volume_change_5d = (
        (last_five_average - prior_five_average) / prior_five_average
        if last_five_average is not None and prior_five_average not in (None, 0.0) else None
    )
    ma5, ma20, ma60 = (_trailing_mean(closes, size) for size in (5, 20, 60))
    latest_close = closes[-1] if closes else None
    def relative(ma: float | None) -> str:
        if latest_close is None or ma is None: return "未覆盖"
        return "上方" if latest_close > ma else "下方" if latest_close < ma else "持平"
    arrangement = (
        "多头排列" if None not in (ma5, ma20, ma60) and ma5 > ma20 > ma60 else
        "空头排列" if None not in (ma5, ma20, ma60) and ma5 < ma20 < ma60 else
        "交织" if None not in (ma5, ma20, ma60) else "未覆盖"
    )
    if arrangement == "未覆盖":
        gaps.append("均线排列未覆盖")
    if len(closes) < 60:
        gaps.append("MACD 交叉状态未覆盖")
    if volume_change_5d is None:
        gaps.append("5日量能变化未覆盖")

    money_flow_facts = money_flow.as_facts() if money_flow is not None else MoneyFlowFacts()
    if money_flow_facts.data_gap:
        gaps.append(money_flow_facts.data_gap)

    metrics = compute_bar_risk_and_position_metrics(
        ordered,
        ts_code=ts_code or (ordered[-1].ts_code if ordered else None),
        security_name=security_name,
    )

    return TechnicalSnapshot(
        as_of=ordered[-1].traded_at if ordered else None,
        bar_count=len(ordered),
        daily_source_ids=tuple(bar.source_id for bar in ordered),
        moving_averages=MovingAverageFacts(
            ma5=ma5, ma20=ma20, ma60=ma60,
        ),
        close_vs_ma=CloseVsMovingAverageFacts(relative(ma5), relative(ma20), relative(ma60)),
        ma_arrangement=arrangement,
        macd=_macd(closes),
        volume=VolumeFacts(
            latest_volume=latest_volume,
            average_volume_5d=_trailing_mean(volumes, 5),
            average_volume_20d=_trailing_mean(volumes, 20),
            volume_ratio_5d=volume_ratio,
            volume_change_5d=volume_change_5d,
        ),
        money_flow=money_flow_facts,
        coverage=TechnicalCoverageFacts(
            daily_bars="可用" if ordered else "数据不足",
            moving_averages="可用" if ma60 is not None else "数据不足",
            macd="可用" if len(closes) >= 60 else "数据不足",
            volume="可用" if volume_change_5d is not None and _trailing_mean(volumes, 20) is not None else "数据不足",
            money_flow="可用" if money_flow_facts.coverage == "可用" else "来源不可用",
            daily_bars_reason=None if ordered else "未找到缓存日线",
            moving_averages_reason=None if ma60 is not None else "日线不足60根",
            macd_reason=None if len(closes) >= 60 else "日线不足60根",
            volume_reason=(None if volume_change_5d is not None and _trailing_mean(volumes, 20) is not None else "日线不足20根或缺少5日量能对比窗口"),
            money_flow_reason=None if money_flow_facts.coverage == "可用" else (money_flow_facts.data_gap or "资金流来源不可用"),
        ),
        data_gaps=tuple(gaps),
        position_liquidity=PositionLiquidityFacts(
            avg_amount_20d_yuan=metrics.avg_amount_20d_yuan,
            low_liquidity_2e=metrics.low_liquidity_2e,
            chg_5d_pct=metrics.chg_5d_pct,
            zone_window_bars=metrics.zone_window_bars,
            zone_120d=metrics.zone_120d,
            chase_high_warning=metrics.chase_high_warning,
            next_limit_up=metrics.next_limit_up,
            next_limit_down=metrics.next_limit_down,
            limit_ratio=metrics.limit_ratio,
        ),
        historical_risk=HistoricalRiskFacts(
            window_bars=metrics.risk_window_bars,
            ann_vol_pct=metrics.ann_vol_pct,
            max_drawdown_pct=metrics.max_drawdown_pct,
            worst_5d_pct=metrics.worst_5d_pct,
            worst_20d_pct=metrics.worst_20d_pct,
        ),
    )
