"""Fast cross-sectional full-market sync and single-flight startup warmup.

Instead of issuing thousands of per-stock HTTP calls, this service fetches
whole-market snapshots by trade date / report period (typically 1-10 calls for
incremental daily warmup, or ~65 concurrent trade-date calls on an empty cache)
and materializes ``stock_screener_snapshot`` + ``hot_stocks`` for instant
(<15ms) paginated screening.

Design guarantees:
- Zero LLM calls.
- Full source provenance (SourceReference) on every ingested fact.
- Missing/unavailable facts remain honestly uncovered; never fabricated.
- Single-stock news, CNINFO link lookups, and slow soft-risk checks are
  deliberately excluded and remain on-demand inside single-stock refresh or
  pre-brief enrichment.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from math import isfinite
import re
from threading import Lock, Thread
from typing import Any, Literal

from finscope.config import Settings
from finscope.data.models import DailyBar, Security
from finscope.models import SourceReference
from finscope.research.facts import (
    FactAvailability,
    FactDomain,
    RiskSnapshot,
    SourceStatus,
    ValuationSnapshot,
    VerifiedEvent,
)
from finscope.research.factors import (
    FactorContext,
    calc_liquidity_position_v1,
    calc_risk_lowvol_v1,
)
from finscope.research.risk_checks import VerifiedSecurityName, build_hard_risk_snapshot
from finscope.research.scoring import (
    FinancialSnapshot,
    IndustryKind,
    IndustryProfile,
    RATING_LABELS,
    ResearchScorecard,
    ResearchStyle,
    ScorePolicy,
    build_scorecard,
)
from finscope.services.event_impact_rules import classify_event_impacts
from finscope.storage import (
    HotStockItem,
    MarketRankingItem,
    ScreenerSnapshotRow,
    SQLiteRepository,
)


_TS_CODE_RE = re.compile(r"^\d{6}\.(?:SH|SZ|BJ)$")
_FINANCIAL_MARKERS = ("银行", "证券", "券商", "保险", "多元金融", "金融服务", "信托", "期货")
_MIN_EFFECTIVE_PEERS = 10
_QUALIFIED_NO_HARD_RISK = "未发现已验证熔断项，不代表全部风险已核查。"


@dataclass(frozen=True, slots=True)
class WarmupStatus:
    """Read-only progress snapshot safe for browser polling."""

    state: Literal["idle", "syncing", "ready", "offline_cached", "failed"]
    stage: str
    stage_label: str
    progress_percent: int
    data_as_of: str | None = None
    covered_count: int = 0
    total_count: int = 0
    scored_count: int = 0
    started_at: str | None = None
    completed_at: str | None = None
    updated_at: str | None = None
    error_code: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "state": self.state,
            "stage": self.stage,
            "stage_label": self.stage_label,
            "progress_percent": self.progress_percent,
            "data_as_of": self.data_as_of,
            "covered_count": self.covered_count,
            "total_count": self.total_count,
            "scored_count": self.scored_count,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "updated_at": self.updated_at,
            "error_code": self.error_code,
        }


@dataclass(frozen=True, slots=True)
class FastMarketSyncSummary:
    total_count: int
    scored_count: int
    covered_count: int
    daily_dates_fetched: int
    data_as_of: datetime | None
    used_providers: tuple[str, ...]


@dataclass(slots=True)
class MarketBatchClients:
    """Optional injected batch clients for deterministic offline testing."""

    tushare_client: Any | None = None
    akshare_module: Any | None = None
    eastmoney_valuation_client: Any | None = None
    tencent_valuation_client: Any | None = None
    datacenter_financial_client: Any | None = None
    csi300_universe_provider: Any | None = None
    cold_start_trading_days: int = 65
    max_daily_workers: int = 3
    financial_ttl_days: int = 14


@dataclass(slots=True)
class _SpotQuote:
    ts_code: str
    name: str
    latest_price: float | None = None
    change_percent: float | None = None
    turnover_rate: float | None = None
    volume: float | None = None
    amount: float | None = None
    pe_ttm: float | None = None
    pb: float | None = None


def _call_with_timeout(fn: Callable[[], Any], timeout_seconds: float) -> Any:
    """Execute a blocking third-party call without letting timeouts stall shutdown."""

    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="finscope-provider-call")
    future = pool.submit(fn)
    try:
        return future.result(timeout=timeout_seconds)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _safe_float(value: object) -> float | None:
    if value in (None, "", "-", "--", "nan", "NaN"):
        return None
    try:
        parsed = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None
    return parsed if isfinite(parsed) else None


def _positive_float(value: object) -> float | None:
    parsed = _safe_float(value)
    return parsed if parsed is not None and parsed > 0 else None


def _normalize_ts_code(raw: object) -> str | None:
    text = str(raw or "").strip().upper()
    if not text:
        return None
    if _TS_CODE_RE.fullmatch(text):
        return text
    if text.endswith(".0") and text[:-2].isdigit():
        text = text[:-2]
    prefix = ""
    for candidate in ("SH", "SZ", "BJ"):
        if text.startswith(candidate) and text[2:].isdigit():
            prefix = candidate
            text = text[2:]
            break
    if "." in text:
        digits, suffix = text.split(".", 1)
        digits = digits.zfill(6)
        if digits.isdigit() and len(digits) == 6 and suffix in {"SH", "SZ", "BJ"}:
            return f"{digits}.{suffix}"
        return None
    digits = text.zfill(6)
    if not digits.isdigit() or len(digits) != 6:
        return None
    if prefix:
        return f"{digits}.{prefix}"
    if digits.startswith("6"):
        return f"{digits}.SH"
    if digits.startswith(("4", "8", "9")):
        return f"{digits}.BJ"
    return f"{digits}.SZ"


def _industry_kind(name: str) -> IndustryKind:
    return (
        IndustryKind.FINANCIAL
        if any(marker in name for marker in _FINANCIAL_MARKERS)
        else IndustryKind.NON_FINANCIAL
    )


def _parse_date_text(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return datetime.combine(value, time.min)
    text = str(value or "").strip()
    if not text:
        return None
    normalized = text.replace("/", "-")
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(normalized[:19], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(normalized.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _latest_forecast_period(now: datetime) -> str:
    if now.month >= 10:
        return f"{now.year}1231"
    if now.month >= 7:
        return f"{now.year}0630"
    if now.month >= 4:
        return f"{now.year}0331"
    return f"{now.year - 1}1231"


def _candidate_financial_periods(now: datetime) -> tuple[str, ...]:
    """Return most recent published quarter-end dates in descending order."""

    y, m = now.year, now.month
    if m >= 11:
        return (f"{y}0930", f"{y}0630")
    if m >= 9:
        return (f"{y}0630", f"{y}0331")
    if m >= 5:
        return (f"{y}0331", f"{y - 1}1231")
    return (f"{y - 1}0930", f"{y - 1}0630")


def _candidate_risk_summary(
    card: ResearchScorecard | None,
    snapshot: RiskSnapshot | None,
) -> tuple[str, str, str]:
    """Return (label, tone, qualified_wording) matching read_models semantics."""

    if card is not None and card.hard_risk_triggered:
        return (
            "已触发硬风险熔断",
            "risk",
            "已保存评分卡记录了硬风险熔断；请查看核查来源与数据时间。",
        )
    if snapshot is None:
        return (
            "硬风险核查未覆盖",
            "uncovered",
            "尚无已保存的硬风险核查快照；数据缺失不代表无风险。",
        )
    states = {item.status.value for item in snapshot.checks}
    if "verified_present" in states:
        return (
            "存在已验证熔断项",
            "risk",
            "已保存核查快照存在已验证风险；请查看来源与核查时间。",
        )
    if "verified_absent" in states:
        return (
            "未发现已验证硬风险熔断",
            "uncovered",
            _QUALIFIED_NO_HARD_RISK,
        )
    if "stale" in states:
        return (
            "硬风险核查数据过期",
            "watch",
            "已保存的硬风险核查存在过期项；不代表当前无风险。",
        )
    if "unavailable" in states:
        return (
            "硬风险来源不可用",
            "uncovered",
            "已保存的风险来源不可用；数据缺失不代表无风险。",
        )
    return (
        "硬风险核查未覆盖",
        "uncovered",
        "已保存的硬风险核查范围不完整；数据缺失不代表无风险。",
    )


def _card_reason(card: ResearchScorecard | None) -> str:
    if card is None:
        return "行情快照已同步，等待评分计算"
    if card.hard_risk_triggered:
        return "已触发硬风险熔断"
    reasons: list[str] = []
    if card.coverage_rate < 0.8:
        reasons.append("数据覆盖率限制")
    reasons.extend(card.data_gaps[:1])
    return "；".join(reasons) if reasons else "评分卡数据完整"


def rebuild_screener_from_cache(
    repository: SQLiteRepository,
    *,
    spot_quotes: dict[str, _SpotQuote] | None = None,
    hot_ranks: dict[str, int] | None = None,
    now: datetime | None = None,
    bars_by_code: dict[str, list[DailyBar]] | None = None,
) -> tuple[int, int]:
    """Rebuild stock_screener_snapshot + high_score hot list purely from SQLite.

    Returns ``(total_rows, scored_rows)``. Never contacts any provider or LLM.
    """

    current = now or datetime.now()
    quotes = spot_quotes or {}
    ranks = hot_ranks or {}

    securities: dict[str, Security] = {}
    for item in repository.list_security_directory():
        securities[item.ts_code] = item
    for item in repository.list_securities():
        securities[item.ts_code] = item
    for code, quote in quotes.items():
        securities.setdefault(code, Security(ts_code=code, name=quote.name))

    if not securities:
        return 0, 0

    watchlist_codes = {
        entry.ts_code for entry in repository.list_watchlist_entries(enabled_only=True)
    }
    csi300_codes = {member.ts_code for member in repository.list_csi300_constituents()}
    industries = repository.list_all_industry_profiles()
    valuations = repository.list_all_valuation_snapshots()
    risks = repository.list_all_risk_snapshots()
    latest_dates = repository.latest_daily_bar_dates()
    scorecards: dict[str, ResearchScorecard] = {}
    for card in repository.list_latest_scorecards():
        scorecards.setdefault(card.ts_code, card)

    existing_hot = repository.list_hot_stocks(category="popularity", limit=100).get("popularity", [])
    if not ranks and existing_hot:
        ranks = {item.ts_code: item.rank for item in existing_hot}

    rows: list[ScreenerSnapshotRow] = []
    scored_count = 0
    for ts_code, sec in securities.items():
        quote = quotes.get(ts_code)
        card = scorecards.get(ts_code)
        ind = industries.get(ts_code)
        val = valuations.get(ts_code)
        risk_snap = risks.get(ts_code)
        risk_label, risk_tone, risk_wording = _candidate_risk_summary(card, risk_snap)

        if card is not None:
            scored_count += 1
        as_of = (
            card.as_of
            if card is not None
            else latest_dates.get(ts_code)
            or (val.as_of if val is not None else None)
            or (current if quote is not None else None)
        )
        liq_score = card.factor_scores.get("liquidity_position") if card is not None else None
        lowvol_score = card.factor_scores.get("risk_lowvol") if card is not None else None
        if card is not None and bars_by_code is not None and (liq_score is None or lowvol_score is None):
            stock_bars = bars_by_code.get(ts_code, [])
            if stock_bars:
                base_ctx = FactorContext(
                    ts_code=ts_code,
                    as_of=card.as_of,
                    industry_kind=card.industry_kind,
                    bars=stock_bars,
                    financial_snapshot=None,
                    valuation_snapshot=None,
                    verified_events=(),
                    max_age_days=10,
                    params={},
                )
                if liq_score is None:
                    liq_score = calc_liquidity_position_v1(base_ctx).score
                if lowvol_score is None:
                    lowvol_score = calc_risk_lowvol_v1(base_ctx).score

        rows.append(
            ScreenerSnapshotRow(
                ts_code=ts_code,
                name=quote.name if quote and quote.name else sec.name,
                industry_name=(
                    ind.industry_name
                    if ind is not None
                    else (val.industry_name if val is not None else None)
                ),
                latest_price=quote.latest_price if quote else None,
                change_percent=quote.change_percent if quote else None,
                turnover_rate=quote.turnover_rate if quote else None,
                volume=quote.volume if quote else None,
                amount=quote.amount if quote else None,
                pe_ttm=(
                    val.pe_ttm
                    if val is not None and val.pe_ttm is not None
                    else (quote.pe_ttm if quote else None)
                ),
                pb=(
                    val.pb
                    if val is not None and val.pb is not None
                    else (quote.pb if quote else None)
                ),
                hot_rank=ranks.get(ts_code),
                is_csi300=ts_code in csi300_codes,
                in_watchlist=ts_code in watchlist_codes,
                score=card.score if card is not None else None,
                rating=RATING_LABELS[card.rating] if card is not None else None,
                coverage_rate=card.coverage_rate if card is not None else None,
                hard_risk_triggered=bool(card.hard_risk_triggered) if card is not None else False,
                risk_penalty=card.risk_penalty if card is not None else 0.0,
                risk_label=risk_label,
                risk_tone=risk_tone,
                risk_qualified_wording=risk_wording,
                reason=_card_reason(card),
                data_gaps=tuple(card.data_gaps) if card is not None else (),
                as_of=as_of,
                updated_at=current,
                technical_score=card.factor_scores.get("technical") if card is not None else None,
                fundamental_score=card.factor_scores.get("fundamental") if card is not None else None,
                valuation_score=card.factor_scores.get("valuation") if card is not None else None,
                event_delta=float(card.factor_details.get("event", {}).get("delta") or 0.0) if card is not None else 0.0,
                technical_rating=(
                    str(card.factor_details.get("technical", {}).get("tv_rating"))
                    if card is not None and card.factor_details.get("technical", {}).get("tv_rating") is not None
                    else None
                ),
                liquidity_position_score=liq_score,
                risk_lowvol_score=lowvol_score,
            )
        )

    repository.bulk_upsert_screener_snapshots(rows)

    # Update high_score hot list from freshly materialized rows
    high_score_rows = sorted(
        (
            row for row in rows
            if row.score is not None
            and not row.hard_risk_triggered
            and row.rating in {"强烈看多", "看多", "强烈关注", "适度关注"}
        ),
        key=lambda item: (-(item.score or 0.0), -(item.coverage_rate or 0.0), item.ts_code),
    )[:30]
    if not high_score_rows:
        high_score_rows = sorted(
            (row for row in rows if row.score is not None and not row.hard_risk_triggered),
            key=lambda item: (-(item.score or 0.0), -(item.coverage_rate or 0.0), item.ts_code),
        )[:30]
    if high_score_rows:
        repository.replace_hot_stocks(
            "high_score",
            [
                HotStockItem(
                    category="high_score",
                    rank=idx,
                    ts_code=row.ts_code,
                    name=row.name,
                    industry_name=row.industry_name,
                    latest_price=row.latest_price,
                    change_percent=row.change_percent,
                    amount=row.amount,
                    score=row.score,
                    rating=row.rating,
                    hard_risk_triggered=row.hard_risk_triggered,
                    risk_label=row.risk_label,
                    risk_tone=row.risk_tone,
                    source_id="derived-high-score",
                    as_of=row.as_of or current,
                    updated_at=current,
                )
                for idx, row in enumerate(high_score_rows, start=1)
            ],
        )

    return len(rows), scored_count


class FastMarketSyncService:
    """Cross-sectional batch market sync + full-market deterministic scoring."""

    def __init__(
        self,
        repository: SQLiteRepository,
        settings: Settings,
        *,
        clients: MarketBatchClients | None = None,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self.repository = repository
        self.settings = settings
        self._clients = clients or MarketBatchClients()
        self._akshare_injected = self._clients.akshare_module is not None
        self._now = now

    def _tushare(self) -> Any | None:
        if self._clients.tushare_client is not None:
            return self._clients.tushare_client
        if not self.settings.has_tushare_token:
            return None
        try:
            import tushare

            self._clients.tushare_client = tushare.pro_api(self.settings.tushare_token)
            return self._clients.tushare_client
        except Exception:
            return None

    def _akshare(self) -> Any | None:
        if self._clients.akshare_module is not None:
            return self._clients.akshare_module
        try:
            import akshare

            self._clients.akshare_module = akshare
            return akshare
        except Exception:
            return None

    def run(
        self,
        *,
        on_progress: Callable[[WarmupStatus], None] | None = None,
    ) -> FastMarketSyncSummary:
        started_at = self._now()
        used_providers: list[str] = []

        def emit(stage: str, label: str, pct: int, *, total: int = 0, covered: int = 0, scored: int = 0, data_as_of: datetime | None = None) -> None:
            if on_progress is None:
                return
            on_progress(
                WarmupStatus(
                    state="syncing",
                    stage=stage,
                    stage_label=label,
                    progress_percent=pct,
                    data_as_of=data_as_of.date().isoformat() if data_as_of else None,
                    covered_count=covered,
                    total_count=total,
                    scored_count=scored,
                    started_at=started_at.isoformat(),
                    updated_at=self._now().isoformat(),
                )
            )

        # ---- T0: Directory + Industry + Spot + Hot Stocks (~3-5s) ----
        emit("directory_and_spot", "正在同步全 A 股目录、实时快照与人气榜…", 12)
        securities_by_code, verified_names, industry_source_id = self._sync_directory_and_industries(started_at, used_providers)
        spot_quotes, spot_provider = self._fetch_full_market_spot(
            started_at, used_providers, ts_codes=tuple(securities_by_code.keys()),
        )
        if spot_quotes:
            for code, quote in spot_quotes.items():
                if code not in securities_by_code:
                    securities_by_code[code] = Security(ts_code=code, name=quote.name)
            self.repository.upsert_securities_and_directory(list(securities_by_code.values()))
        hot_ranks = self._sync_hot_stocks_and_rankings(
            spot_quotes=spot_quotes,
            spot_provider=spot_provider,
            securities=securities_by_code,
            now=started_at,
            used_providers=used_providers,
        )
        # Immediately materialize initial T0 screener so homepage is populated within seconds!
        total_t0, scored_t0 = rebuild_screener_from_cache(
            self.repository, spot_quotes=spot_quotes, hot_ranks=hot_ranks, now=started_at,
        )

        # ---- T1a: Cross-sectional Incremental Daily Bars ----
        emit(
            "daily_bars",
            f"已展示 {total_t0} 只全 A 股快照，正在横截面补齐最新交易日 K 线…",
            35,
            total=total_t0,
            covered=total_t0,
            scored=scored_t0,
        )
        self._ensure_csi300_directory(started_at)
        daily_dates_fetched, latest_market_dt = self._sync_daily_bars_cross_section(
            securities_by_code, started_at, used_providers,
        )
        if not spot_quotes and latest_market_dt is not None:
            # If spot endpoint was unavailable, backfill latest prices/changes from the newest daily bars
            spot_quotes = self._spot_from_latest_bars(latest_market_dt, securities_by_code)
            if spot_quotes:
                self._sync_hot_stocks_and_rankings(
                    spot_quotes=spot_quotes,
                    spot_provider="Tushare·最新日线",
                    securities=securities_by_code,
                    now=latest_market_dt,
                    used_providers=used_providers,
                )

        # ---- T1b: Cross-sectional Valuation Percentiles + Forecasts + Hard Risks ----
        emit(
            "valuation_and_events",
            "正在一次性计算全市场行业估值分位与硬风险核查…",
            62,
            total=len(securities_by_code) or total_t0,
            covered=len(securities_by_code) or total_t0,
            scored=scored_t0,
            data_as_of=latest_market_dt,
        )
        val_as_of = latest_market_dt or started_at
        self._sync_valuation_cross_section(
            val_as_of, started_at, used_providers, spot_quotes=spot_quotes,
        )
        forecasts_by_code, forecast_source_ids = self._sync_performance_forecasts_batch(
            started_at, used_providers, known_codes=set(securities_by_code.keys()),
        )
        self._build_and_save_hard_risks_batch(
            securities_by_code=securities_by_code,
            verified_names=verified_names,
            forecasts_by_code=forecasts_by_code,
            forecast_source_ids=forecast_source_ids,
            as_of=val_as_of,
        )

        # ---- T1c: TTL-gated Cross-sectional Batch Financials ----
        emit(
            "financials",
            "正在核验并批量补齐最新财报指标…",
            78,
            total=len(securities_by_code) or total_t0,
            covered=len(securities_by_code) or total_t0,
            scored=scored_t0,
            data_as_of=latest_market_dt,
        )
        self._sync_batch_financials_if_stale(
            securities_by_code, as_of=val_as_of, checked_at=started_at, used_providers=used_providers,
        )

        # ---- T1d: Full-Market Deterministic Scoring & Screener Materialization ----
        emit(
            "scoring",
            "正在全市场计算确定性关注评分并更新筛选表…",
            90,
            total=len(securities_by_code) or total_t0,
            covered=len(securities_by_code) or total_t0,
            scored=scored_t0,
            data_as_of=latest_market_dt,
        )
        total_rows, scored_rows, data_as_of = self._score_full_market_and_materialize(
            securities_by_code=securities_by_code,
            spot_quotes=spot_quotes,
            hot_ranks=hot_ranks,
            market_as_of=latest_market_dt,
            now=self._now(),
        )
        self._enrich_hot_stocks_with_scores(now=self._now())

        return FastMarketSyncSummary(
            total_count=total_rows,
            scored_count=scored_rows,
            covered_count=total_rows,
            daily_dates_fetched=daily_dates_fetched,
            data_as_of=data_as_of,
            used_providers=tuple(dict.fromkeys(used_providers)),
        )

    def _sync_directory_and_industries(
        self, now: datetime, used_providers: list[str],
    ) -> tuple[dict[str, Security], dict[str, VerifiedSecurityName], str | None]:
        securities: dict[str, Security] = {}
        verified_names: dict[str, VerifiedSecurityName] = {}
        profiles: list[IndustryProfile] = []
        source_id: str | None = None

        ts_client = self._tushare()
        if ts_client is not None:
            try:
                frame = ts_client.stock_basic(
                    exchange="", list_status="L", fields="ts_code,name,industry",
                )
                rows = frame.to_dict("records")
            except Exception:
                rows = []
            if rows:
                used_providers.append("Tushare")
                source_id = f"tushare-stock-basic-universe-{now:%Y%m%d}"
                self.repository.upsert_sources([
                    SourceReference(
                        source_id=source_id,
                        source_type="financial",
                        title=f"Tushare 全 A 股证券与行业目录 {now:%Y-%m-%d}",
                        published_at=now,
                        excerpt=f"单次全市场 stock_basic 同步，覆盖 {len(rows)} 只上市证券。",
                    )
                ])
                for row in rows:
                    code = _normalize_ts_code(row.get("ts_code"))
                    name = str(row.get("name") or "").strip()
                    if not code or not name:
                        continue
                    securities[code] = Security(ts_code=code, name=name)
                    verified_names[code] = VerifiedSecurityName(
                        name=name, as_of=now, source_id=source_id, verified=True,
                    )
                    industry_name = str(row.get("industry") or "").strip()
                    if industry_name:
                        profiles.append(
                            IndustryProfile(
                                ts_code=code,
                                industry_name=industry_name,
                                industry_kind=_industry_kind(industry_name),
                                source_id=source_id,
                                updated_at=now,
                                source_verified=True,
                            )
                        )
                self.repository.upsert_securities_and_directory(list(securities.values()))
                if profiles:
                    self.repository.save_industry_profiles_batch(profiles)
                return securities, verified_names, source_id

        # Fallback: free Baostock full-market industry directory when Tushare is absent
        try:
            from finscope.services.baostock_market_facts import BaostockMarketFactsProvider

            existing_profiles = self.repository.list_all_industry_profiles()
            if len(existing_profiles) < 1000:
                facts_by_code = _call_with_timeout(
                    lambda: BaostockMarketFactsProvider().fetch_all_industries(checked_at=now),
                    20.0,
                )
                bs_sources: list[SourceReference] = []
                bs_profiles: list[IndustryProfile] = []
                for facts in facts_by_code.values():
                    bs_sources.extend(facts.sources)
                    if facts.industry is not None and facts.industry.source_verified:
                        bs_profiles.append(facts.industry)
                if bs_sources:
                    self.repository.upsert_sources(bs_sources)
                if bs_profiles:
                    self.repository.save_industry_profiles_batch(bs_profiles)
                    used_providers.append("Baostock")
        except Exception:
            pass

        # Fallback: existing local securities + directory
        for item in self.repository.list_security_directory():
            securities[item.ts_code] = item
        for item in self.repository.list_securities():
            securities[item.ts_code] = item
        return securities, verified_names, source_id

    def _fetch_full_market_spot(
        self,
        now: datetime,
        used_providers: list[str],
        *,
        ts_codes: tuple[str, ...] = (),
    ) -> tuple[dict[str, _SpotQuote], str | None]:
        # In production (no injected AKShare test mock), prefer direct Tencent
        # batch qt.gtimg.cn (100 codes/req x 8 workers -> ~2-3s for all 5,500+
        # stocks with price, turnover, volume, amount, AND PE/PB; zero WAF).
        use_direct_tencent = (
            self._clients.tencent_valuation_client is not None
            or (not self._akshare_injected and bool(ts_codes))
        )
        if use_direct_tencent:
            try:
                tx_client = self._clients.tencent_valuation_client
                if tx_client is None:
                    from finscope.services.tencent_valuation_universe import (
                        TencentValuationUniverseProvider,
                    )

                    tx_client = TencentValuationUniverseProvider(ts_codes=ts_codes)
                tx_quotes = _call_with_timeout(
                    lambda: tx_client.fetch_quotes(ts_codes=ts_codes or None, as_of=now),
                    20.0,
                )
                quotes: dict[str, _SpotQuote] = {}
                for item in tx_quotes:
                    quotes[item.ts_code] = _SpotQuote(
                        ts_code=item.ts_code,
                        name=item.name,
                        latest_price=item.latest_price,
                        change_percent=item.change_percent,
                        turnover_rate=item.turnover_rate,
                        volume=item.volume,
                        amount=item.amount,
                        pe_ttm=item.pe_ttm,
                        pb=item.pb,
                    )
                if quotes:
                    used_providers.append("Tencent·批量行情")
                    return quotes, "Tencent·批量行情"
            except Exception:
                pass

        ak = self._akshare()
        if ak is None:
            return {}, None
        fetchers: list[tuple[str, Callable[[], Any], bool]] = []
        # Prefer Tencent spot before Eastmoney to avoid triggering Eastmoney push2
        # IP rate-limiting that blocks single-stock money-flow & valuation fallbacks.
        if hasattr(ak, "stock_zh_a_spot_tx"):
            fetchers.append(("AKShare·腾讯", ak.stock_zh_a_spot_tx, True))
        if hasattr(ak, "stock_zh_a_spot_em"):
            fetchers.append(("AKShare·东方财富", ak.stock_zh_a_spot_em, False))

        for provider_label, fetcher, is_tx in fetchers:
            try:
                frame = _call_with_timeout(fetcher, 8.0)
                rows = frame.to_dict("records")
            except Exception:
                continue
            quotes: dict[str, _SpotQuote] = {}
            for row in rows:
                code = _normalize_ts_code(row.get("code" if is_tx else "代码"))
                name = str(row.get("name" if is_tx else "名称") or "").strip()
                if not code or not name:
                    continue
                price = _safe_float(row.get("zxj" if is_tx else "最新价"))
                chg = _safe_float(row.get("zdf" if is_tx else "涨跌幅"))
                vol = _safe_float(row.get("volume" if is_tx else "成交量"))
                amt = _safe_float(row.get("turnover" if is_tx else "成交额"))
                turn = _safe_float(row.get("hsl" if is_tx else "换手率"))
                pe = _positive_float(row.get("市盈率-动态")) if not is_tx else None
                pb = _positive_float(row.get("市净率")) if not is_tx else None
                quotes[code] = _SpotQuote(
                    ts_code=code, name=name, latest_price=price, change_percent=chg,
                    turnover_rate=turn, volume=vol, amount=amt, pe_ttm=pe, pb=pb,
                )
            if quotes:
                used_providers.append(provider_label)
                return quotes, provider_label
        return {}, None

    def _sync_hot_stocks_and_rankings(
        self,
        *,
        spot_quotes: dict[str, _SpotQuote],
        spot_provider: str | None,
        securities: dict[str, Security],
        now: datetime,
        used_providers: list[str],
    ) -> dict[str, int]:
        industries = self.repository.list_all_industry_profiles()
        hot_ranks: dict[str, int] = {}
        popularity_items: list[HotStockItem] = []

        ak = self._akshare()
        if ak is not None and hasattr(ak, "stock_hot_rank_em"):
            try:
                frame = _call_with_timeout(ak.stock_hot_rank_em, 10.0)
                rows = frame.to_dict("records")
            except Exception:
                rows = []
            if rows:
                used_providers.append("AKShare·东财人气榜")
                hot_source_id = f"akshare-hot-rank-em-{now:%Y%m%d%H}"
                self.repository.upsert_sources([
                    SourceReference(
                        source_id=hot_source_id,
                        source_type="market",
                        title=f"东方财富 A 股人气榜 {now:%Y-%m-%d %H:%M}",
                        published_at=now,
                        excerpt=f"单次全市场人气排行快照，覆盖前 {min(len(rows), 100)} 只活跃个股。",
                    )
                ])
                for idx, row in enumerate(rows[:100], start=1):
                    code = _normalize_ts_code(row.get("代码") or row.get("股票代码"))
                    if not code:
                        continue
                    rank_val = int(_safe_float(row.get("当前排名")) or idx)
                    hot_ranks[code] = rank_val
                    if len(popularity_items) < 30:
                        quote = spot_quotes.get(code)
                        sec = securities.get(code)
                        ind = industries.get(code)
                        name = (
                            str(row.get("股票名称") or row.get("名称") or "").strip()
                            or (quote.name if quote else "")
                            or (sec.name if sec else code)
                        )
                        popularity_items.append(
                            HotStockItem(
                                category="popularity",
                                rank=len(popularity_items) + 1,
                                ts_code=code,
                                name=name,
                                industry_name=ind.industry_name if ind else None,
                                latest_price=(
                                    quote.latest_price
                                    if quote and quote.latest_price is not None
                                    else _safe_float(row.get("最新价"))
                                ),
                                change_percent=(
                                    quote.change_percent
                                    if quote and quote.change_percent is not None
                                    else _safe_float(row.get("涨跌幅"))
                                ),
                                amount=quote.amount if quote else None,
                                score=None,
                                rating=None,
                                hard_risk_triggered=False,
                                risk_label=None,
                                risk_tone=None,
                                source_id=hot_source_id,
                                as_of=now,
                                updated_at=now,
                            )
                        )
                if popularity_items:
                    self.repository.replace_hot_stocks("popularity", popularity_items)

        if spot_quotes:
            valid_spot = [
                q for q in spot_quotes.values()
                if q.latest_price is not None and q.change_percent is not None
                and q.volume is not None and q.amount is not None
            ]
            # Amount top 30 & gainers top 30
            for category, key_fn in (
                ("amount", lambda q: (-(q.amount or 0.0), q.ts_code)),
                ("gainers", lambda q: (-(q.change_percent or -999.0), q.ts_code)),
            ):
                ranked = sorted(valid_spot, key=key_fn)[:30]
                self.repository.replace_hot_stocks(
                    category,
                    [
                        HotStockItem(
                            category=category,
                            rank=idx,
                            ts_code=q.ts_code,
                            name=q.name,
                            industry_name=(industries[q.ts_code].industry_name if q.ts_code in industries else None),
                            latest_price=q.latest_price,
                            change_percent=q.change_percent,
                            amount=q.amount,
                            score=None,
                            rating=None,
                            hard_risk_triggered=False,
                            risk_label=None,
                            risk_tone=None,
                            source_id=spot_provider or "spot",
                            as_of=now,
                            updated_at=now,
                        )
                        for idx, q in enumerate(ranked, start=1)
                    ],
                )
            # Also keep market_ranking_items fresh for WatchlistPage rankings tab
            sorters = {
                "gainers": lambda q: (-(q.change_percent or -999.0), q.ts_code),
                "losers": lambda q: (q.change_percent if q.change_percent is not None else 999.0, q.ts_code),
                "volume": lambda q: (-(q.volume or 0.0), q.ts_code),
                "amount": lambda q: (-(q.amount or 0.0), q.ts_code),
            }
            ranking_items = [
                MarketRankingItem(
                    ranking_type=rtype,
                    rank=rank,
                    ts_code=q.ts_code,
                    name=q.name,
                    latest_price=float(q.latest_price or 0.0),
                    change_percent=float(q.change_percent or 0.0),
                    volume=float(q.volume or 0.0),
                    amount=float(q.amount or 0.0),
                    as_of=now,
                    industry_name=(industries[q.ts_code].industry_name if q.ts_code in industries else None),
                    industry_source=(industries[q.ts_code].source_id if q.ts_code in industries else None),
                    industry_checked_at=now if q.ts_code in industries else None,
                )
                for rtype, sorter in sorters.items()
                for rank, q in enumerate(sorted(valid_spot, key=sorter)[:10], start=1)
            ]
            if ranking_items:
                self.repository.replace_market_rankings(
                    ranking_items, refreshed_at=now, source=spot_provider or "AKShare",
                )

        return hot_ranks

    def _ensure_csi300_directory(self, now: datetime) -> None:
        try:
            existing = self.repository.list_csi300_constituents()
            if len(existing) == 300:
                return
            provider = self._clients.csi300_universe_provider
            if provider is None:
                from finscope.services.csi300_universe import Csi300UniverseProvider

                provider = Csi300UniverseProvider(akshare_module=self._akshare())
            result = provider.fetch(checked_at=now)
            self.repository.upsert_sources([result.source])
            self.repository.replace_csi300_constituents(
                result.constituents, source_id=result.source.source_id, checked_at=now,
            )
        except Exception:
            return

    def _open_trading_dates(self, ts_client: Any, now: datetime) -> list[str]:
        end_day = now.date()
        start_day = end_day - timedelta(days=max(140, self._clients.cold_start_trading_days * 2))
        try:
            cal = ts_client.trade_cal(
                exchange="SSE",
                start_date=start_day.strftime("%Y%m%d"),
                end_date=end_day.strftime("%Y%m%d"),
                is_open="1",
            )
            dates = sorted(
                str(row.get("cal_date") or "").strip()
                for row in cal.to_dict("records")
                if str(row.get("cal_date") or "").strip().isdigit()
                and int(row.get("is_open", 1)) == 1
                and str(row.get("cal_date") or "").strip() <= end_day.strftime("%Y%m%d")
            )
            if dates:
                return dates
        except Exception:
            pass
        # Fallback: weekdays
        fallback: list[str] = []
        cursor = start_day
        while cursor <= end_day:
            if cursor.weekday() < 5:
                fallback.append(cursor.strftime("%Y%m%d"))
            cursor += timedelta(days=1)
        return fallback

    def _sync_daily_bars_cross_section(
        self,
        securities: dict[str, Security],
        now: datetime,
        used_providers: list[str],
    ) -> tuple[int, datetime | None]:
        latest_by_code = self.repository.latest_daily_bar_dates()
        existing_max = max(latest_by_code.values(), default=None)

        ts_client = self._tushare()
        if ts_client is None:
            return 0, existing_max

        open_dates = self._open_trading_dates(ts_client, now)
        if not open_dates:
            return 0, existing_max

        # Decide incremental vs cold-start window
        target_window = open_dates[-self._clients.cold_start_trading_days:]
        covered_recent = sum(
            1 for dt in latest_by_code.values()
            if existing_max is not None and (existing_max.date() - dt.date()).days <= 5
        )
        universe_threshold = max(1, int(len(securities) * 0.6)) if securities else 1
        if existing_max is not None and covered_recent >= universe_threshold:
            max_str = existing_max.strftime("%Y%m%d")
            dates_to_fetch = [day for day in target_window if day > max_str]
        else:
            dates_to_fetch = target_window

        if not dates_to_fetch:
            return 0, existing_max

        used_providers.append("Tushare")
        known_codes = set(securities)

        def fetch_one_day(trade_date: str) -> tuple[str, list[dict[str, Any]]]:
            import time as _time

            for attempt in range(2):
                try:
                    frame = ts_client.daily(trade_date=trade_date)
                    return trade_date, frame.to_dict("records")
                except Exception:
                    if attempt == 0:
                        _time.sleep(0.4)
                        continue
                    return trade_date, []
            return trade_date, []

        day_records: list[tuple[str, list[dict[str, Any]]]] = []
        worker_limit = max(1, min(self._clients.max_daily_workers, len(dates_to_fetch)))
        with ThreadPoolExecutor(max_workers=worker_limit, thread_name_prefix="finscope-daily-batch") as pool:
            futures = [pool.submit(fetch_one_day, day) for day in dates_to_fetch]
            for future in as_completed(futures):
                day_records.append(future.result())

        sources: list[SourceReference] = []
        bars: list[DailyBar] = []
        new_securities: dict[str, Security] = {}
        fetched_dates = 0
        latest_fetched_dt = existing_max

        for trade_date, rows in sorted(day_records, key=lambda pair: pair[0]):
            if not rows:
                continue
            fetched_dates += 1
            traded_dt = datetime.strptime(trade_date, "%Y%m%d")
            if latest_fetched_dt is None or traded_dt > latest_fetched_dt:
                latest_fetched_dt = traded_dt
            source_id = f"tushare-daily-batch-{trade_date}"
            sources.append(
                SourceReference(
                    source_id=source_id,
                    source_type="market",
                    title=f"Tushare 全市场日线横截面 {traded_dt:%Y-%m-%d}",
                    published_at=traded_dt,
                    excerpt=f"单次 trade_date={trade_date} 批量拉取 {len(rows)} 条日线记录。",
                )
            )
            for row in rows:
                code = _normalize_ts_code(row.get("ts_code"))
                if not code:
                    continue
                if known_codes and code not in known_codes:
                    new_securities[code] = Security(ts_code=code, name=code)
                o = _safe_float(row.get("open"))
                h = _safe_float(row.get("high"))
                lo = _safe_float(row.get("low"))
                c = _safe_float(row.get("close"))
                v = _safe_float(row.get("vol"))
                if None in (o, h, lo, c, v) or o <= 0 or h <= 0 or lo <= 0 or c <= 0 or v < 0:
                    continue
                bars.append(
                    DailyBar(
                        ts_code=code,
                        traded_at=traded_dt,
                        open=o,
                        high=h,
                        low=lo,
                        close=c,
                        volume=v,
                        source_id=source_id,
                    )
                )

        if new_securities:
            self.repository.upsert_securities_and_directory(list(new_securities.values()))
            securities.update(new_securities)
        if sources:
            self.repository.upsert_sources(sources)
        if bars:
            self.repository.upsert_daily_bars(bars)
        return fetched_dates, latest_fetched_dt

    def _spot_from_latest_bars(
        self, latest_dt: datetime, securities: dict[str, Security],
    ) -> dict[str, _SpotQuote]:
        bars_map = self.repository.get_recent_daily_bars_bulk(latest_dt - timedelta(days=10))
        quotes: dict[str, _SpotQuote] = {}
        for code, bars in bars_map.items():
            if not bars:
                continue
            last = bars[-1]
            prev = bars[-2] if len(bars) >= 2 else None
            chg = ((last.close - prev.close) / prev.close * 100.0) if prev and prev.close > 0 else None
            sec = securities.get(code)
            quotes[code] = _SpotQuote(
                ts_code=code,
                name=sec.name if sec else code,
                latest_price=last.close,
                change_percent=round(chg, 2) if chg is not None else None,
                volume=last.volume,
                amount=last.volume * last.close * 100.0,
            )
        return quotes

    def _sync_valuation_cross_section(
        self,
        as_of: datetime,
        checked_at: datetime,
        used_providers: list[str],
        *,
        spot_quotes: dict[str, _SpotQuote] | None = None,
    ) -> int:
        from finscope.services.http_resilience import DEFAULT_CIRCUIT_BREAKER

        profiles = self.repository.list_all_industry_profiles()
        if not profiles:
            return 0

        rows: list[dict[str, Any]] = []
        provider_name = "Tushare"
        valuation_method = "tushare_daily_basic_exact_industry"
        trade_date_str = as_of.strftime("%Y%m%d")

        ts_client = self._tushare()
        ts_injected = self._clients.tushare_client is not None
        if ts_client is not None and (ts_injected or not DEFAULT_CIRCUIT_BREAKER.is_open("tushare:daily_basic")):
            had_error = False
            for offset in range(0, 5):
                candidate_day = (as_of.date() - timedelta(days=offset)).strftime("%Y%m%d")
                try:
                    frame = ts_client.daily_basic(
                        trade_date=candidate_day, fields="ts_code,trade_date,pe_ttm,pb",
                    )
                    candidate_rows = frame.to_dict("records")
                except Exception:
                    had_error = True
                    candidate_rows = []
                if candidate_rows:
                    rows = candidate_rows
                    trade_date_str = candidate_day
                    used_providers.append("Tushare")
                    if not ts_injected:
                        DEFAULT_CIRCUIT_BREAKER.record_success("tushare:daily_basic")
                    break
            if not rows and had_error and not ts_injected:
                DEFAULT_CIRCUIT_BREAKER.record_failure("tushare:daily_basic")

        # Fast zero-extra-call reuse of Tencent batch spot quotes (PE/PB already fetched!)
        if not rows and spot_quotes:
            reused = [
                {
                    "ts_code": code,
                    "trade_date": as_of.strftime("%Y%m%d"),
                    "pe_ttm": q.pe_ttm,
                    "pb": q.pb,
                }
                for code, q in spot_quotes.items()
                if q.pe_ttm is not None or q.pb is not None
            ]
            if len(reused) >= min(len(profiles), 20):
                rows = reused
                provider_name = "Tencent"
                valuation_method = "tencent_qt_exact_industry"
                trade_date_str = as_of.strftime("%Y%m%d")
                used_providers.append("Tencent")

        # Fast Tencent batch fallback (~2-3s for all 5,500+ A-shares, zero WAF)
        if not rows and self._clients.eastmoney_valuation_client is None:
            try:
                tx_client = self._clients.tencent_valuation_client
                if tx_client is None:
                    from finscope.services.tencent_valuation_universe import (
                        TencentValuationUniverseProvider,
                    )

                    tx_client = TencentValuationUniverseProvider(ts_codes=tuple(profiles.keys()))
                rows = _call_with_timeout(
                    lambda: tx_client.fetch_rows(as_of=as_of),
                    20.0,
                )
                provider_name = "Tencent"
                valuation_method = "tencent_qt_exact_industry"
                if rows:
                    dates = [str(r.get("trade_date") or "") for r in rows if str(r.get("trade_date") or "").isdigit()]
                    if dates:
                        trade_date_str = max(dates)
                    used_providers.append("Tencent")
            except Exception:
                rows = []

        if not rows:
            try:
                em_client = self._clients.eastmoney_valuation_client
                if em_client is None:
                    from finscope.services.eastmoney_valuation_universe import (
                        EastmoneyValuationUniverseProvider,
                    )

                    em_client = EastmoneyValuationUniverseProvider()
                rows = _call_with_timeout(lambda: em_client.fetch_rows(as_of=as_of), 15.0)
                provider_name = "Eastmoney"
                valuation_method = "eastmoney_clist_exact_industry"
                if rows:
                    used_providers.append("Eastmoney")
            except Exception:
                rows = []

        if not rows:
            try:
                from finscope.services.sina_valuation_universe import SinaValuationUniverseProvider

                rows = _call_with_timeout(
                    lambda: SinaValuationUniverseProvider(total_timeout=45.0).fetch_rows(as_of=as_of), 48.0,
                )
                provider_name = "Sina"
                valuation_method = "sina_hq_node_exact_industry"
                if rows:
                    used_providers.append("Sina")
            except Exception:
                rows = []

        if not rows:
            return 0

        peer_as_of = _parse_date_text(trade_date_str) or as_of
        by_code: dict[str, tuple[float | None, float | None]] = {}
        for row in rows:
            code = _normalize_ts_code(row.get("ts_code"))
            if not code:
                continue
            by_code[code] = (_positive_float(row.get("pe_ttm")), _positive_float(row.get("pb")))

        if not by_code:
            return 0

        # Group positive PE & PB by verified industry name
        industry_pe: dict[str, list[tuple[str, float]]] = {}
        industry_pb: dict[str, list[tuple[str, float]]] = {}
        for code, profile in profiles.items():
            if not profile.source_verified or code not in by_code:
                continue
            pe, pb = by_code[code]
            if pe is not None:
                industry_pe.setdefault(profile.industry_name, []).append((code, pe))
            if pb is not None:
                industry_pb.setdefault(profile.industry_name, []).append((code, pb))

        evidence_summary = json.dumps(
            {
                "schema": "finscope.valuation-peer-universe-batch.v1",
                "provider": provider_name,
                "method": valuation_method,
                "method_version": "v1",
                "as_of": peer_as_of.strftime("%Y-%m-%d"),
                "stock_count": len(by_code),
                "industry_count": len(industry_pe),
            },
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        source_id = (
            f"{provider_name.lower()}-valuation-batch-{peer_as_of:%Y%m%d}-"
            f"{sha256(evidence_summary.encode()).hexdigest()[:12]}"
        )
        self.repository.upsert_sources([
            SourceReference(
                source_id=source_id,
                source_type="financial",
                title=f"{provider_name} 全市场行业估值分位快照 {peer_as_of:%Y-%m-%d}",
                published_at=peer_as_of,
                excerpt=evidence_summary,
            )
        ])

        # Pre-sort industry lists for O(log N) percentile computation across 5,300 stocks!
        import bisect

        sorted_pe = {ind: sorted(val for _, val in pairs) for ind, pairs in industry_pe.items()}
        sorted_pb = {ind: sorted(val for _, val in pairs) for ind, pairs in industry_pb.items()}

        snapshots: list[ValuationSnapshot] = []
        for code, (pe, pb) in by_code.items():
            profile = profiles.get(code)
            ind_name = profile.industry_name if profile and profile.source_verified else None
            pe_pct: float | None = None
            pb_pct: float | None = None
            pe_peer_cnt: int | None = None
            pb_peer_cnt: int | None = None

            if ind_name:
                if pe is not None and ind_name in sorted_pe:
                    vals = sorted_pe[ind_name]
                    peer_cnt = len(vals) - 1
                    if peer_cnt >= _MIN_EFFECTIVE_PEERS:
                        # Count peer values <= target excluding self (exact match with _percentile)
                        le_including_self = bisect.bisect_right(vals, pe)
                        pe_pct = (le_including_self - 1) / peer_cnt
                        pe_peer_cnt = peer_cnt
                if pb is not None and ind_name in sorted_pb:
                    vals = sorted_pb[ind_name]
                    peer_cnt = len(vals) - 1
                    if peer_cnt >= _MIN_EFFECTIVE_PEERS:
                        le_including_self = bisect.bisect_right(vals, pb)
                        pb_pct = (le_including_self - 1) / peer_cnt
                        pb_peer_cnt = peer_cnt

            has_peer_contract = pe_pct is not None or pb_pct is not None
            snapshots.append(
                ValuationSnapshot(
                    ts_code=code,
                    as_of=peer_as_of,
                    source_ids=(source_id,),
                    pe_ttm=pe,
                    pb=pb,
                    industry_name=ind_name,
                    industry_pe_percentile=round(pe_pct, 4) if pe_pct is not None else None,
                    industry_pb_percentile=round(pb_pct, 4) if pb_pct is not None else None,
                    pe_peer_count=(pe_peer_cnt if pe_peer_cnt is not None else 0) if has_peer_contract else None,
                    pb_peer_count=(pb_peer_cnt if pb_peer_cnt is not None else 0) if has_peer_contract else None,
                    valuation_method=valuation_method if has_peer_contract else None,
                    valuation_method_version="v1" if has_peer_contract else None,
                    peer_evidence_source_id=source_id if has_peer_contract else None,
                    source_verified=True,
                )
            )

        return self.repository.save_valuation_snapshots_batch(snapshots)

    def _sync_performance_forecasts_batch(
        self,
        now: datetime,
        used_providers: list[str],
        *,
        known_codes: set[str] | None = None,
    ) -> tuple[dict[str, list[VerifiedEvent]], tuple[str, ...]]:
        # In production (no injected AKShare test mock), prefer direct
        # datacenter-web RPT_PUBLIC_OP_PREDICT (fast, zero push2 WAF).
        if not self._akshare_injected:
            try:
                from finscope.services.eastmoney_datacenter_financial import (
                    fetch_performance_forecasts_batch,
                )

                dc_result = _call_with_timeout(
                    lambda: fetch_performance_forecasts_batch(
                        now=now, known_codes=known_codes,
                    ),
                    15.0,
                )
                if dc_result is not None and dc_result.events_by_code:
                    used_providers.append("EastmoneyDatacenter·业绩预告")
                    self.repository.upsert_sources(list(dc_result.sources))
                    all_events = [
                        ev for evs in dc_result.events_by_code.values() for ev in evs
                    ]
                    if all_events:
                        self.repository.upsert_verified_events(all_events)
                    return dc_result.events_by_code, (dc_result.batch_source_id,)
            except Exception:
                pass

        ak = self._akshare()
        if ak is None or not hasattr(ak, "stock_yjyg_em"):
            return {}, ()

        period = _latest_forecast_period(now)
        try:
            frame = _call_with_timeout(lambda: ak.stock_yjyg_em(date=period), 15.0)
            rows = frame.to_dict("records")
        except Exception:
            return {}, ()
        if not rows:
            return {}, ()

        used_providers.append("AKShare·业绩预告")
        batch_source_id = f"akshare-yjyg-batch-{period}-{now:%Y%m%d}"
        sources: list[SourceReference] = [
            SourceReference(
                source_id=batch_source_id,
                source_type="announcement",
                title=f"东方财富全市场业绩预告全表 ({period})",
                published_at=now,
                excerpt=f"单次拉取报告期 {period} 业绩预告共 {len(rows)} 条。",
            )
        ]
        events: list[VerifiedEvent] = []
        by_code: dict[str, list[VerifiedEvent]] = {}

        for row in rows:
            code = _normalize_ts_code(row.get("股票代码") or row.get("代码"))
            if not code:
                continue
            change_text = str(row.get("业绩变动") or row.get("预告类型") or "").strip()
            occurred = _parse_date_text(row.get("公告日期"))
            if not change_text or occurred is None or occurred > now + timedelta(days=1):
                continue
            title = f"业绩预告：{change_text}"
            reason = str(row.get("业绩变动原因") or row.get("预告类型") or "").strip()
            suffix = sha256(f"{code}|{occurred.isoformat()}|{title}".encode("utf-8")).hexdigest()[:12]
            event_src_id = f"akshare-yjyg-{code}-{suffix}"
            sources.append(
                SourceReference(
                    source_id=event_src_id,
                    source_type="announcement",
                    title=f"AKShare 业绩预告 · {title}",
                    published_at=occurred,
                    excerpt=reason[:500],
                )
            )
            ev = VerifiedEvent(
                event_id=f"performance_forecast-{code}-{suffix}",
                ts_code=code,
                kind="performance_forecast",
                title=title,
                occurred_at=occurred,
                source_id=event_src_id,
                verified=True,
                severity=None,
            )
            events.append(ev)

        classified = list(classify_event_impacts(events))
        for ev in classified:
            by_code.setdefault(ev.ts_code, []).append(ev)

        self.repository.upsert_sources(sources)
        if classified:
            self.repository.upsert_verified_events(classified)
        return by_code, (batch_source_id,)

    def _build_and_save_hard_risks_batch(
        self,
        *,
        securities_by_code: dict[str, Security],
        verified_names: dict[str, VerifiedSecurityName],
        forecasts_by_code: dict[str, list[VerifiedEvent]],
        forecast_source_ids: tuple[str, ...],
        as_of: datetime,
    ) -> int:
        if not securities_by_code:
            return 0
        existing_events = self.repository.list_all_verified_events_recent(as_of - timedelta(days=35))
        snapshots: list[RiskSnapshot] = []
        for code in securities_by_code:
            sec_name = verified_names.get(code)
            forecasts = forecasts_by_code.get(code, [])
            cached_anns = [
                ev for ev in existing_events.get(code, [])
                if ev.kind in {"official_announcement", "company_announcement", "regulatory_announcement"}
            ]
            if sec_name is None and not forecasts and not cached_anns:
                continue
            ann_sources = tuple(dict.fromkeys(ev.source_id for ev in cached_anns))
            fc_sources = tuple(dict.fromkeys([*forecast_source_ids, *(ev.source_id for ev in forecasts)]))
            snapshots.append(
                build_hard_risk_snapshot(
                    ts_code=code,
                    as_of=as_of,
                    security_name=sec_name,
                    performance_forecasts=forecasts,
                    performance_forecast_coverage_source_ids=fc_sources,
                    official_announcements=cached_anns,
                    official_announcement_coverage_source_ids=ann_sources,
                )
            )
        return self.repository.save_risk_snapshots_batch(snapshots)

    def _sync_batch_financials_if_stale(
        self,
        securities_by_code: dict[str, Security],
        *,
        as_of: datetime,
        checked_at: datetime,
        used_providers: list[str],
    ) -> int:
        if not securities_by_code:
            return 0
        policy = ScorePolicy()
        fresh_since = checked_at - timedelta(days=self._clients.financial_ttl_days)
        fresh_updated_count = self.repository.count_fresh_financial_snapshots(fresh_since)
        # Also verify cached report_period_end is within ScorePolicy.financial_max_age_days
        # so expired reports (e.g. Q1 > 180 days ago) are refreshed rather than treated as fresh.
        all_cached_fin = self.repository.list_all_financial_snapshots()
        valid_period_count = sum(
            1
            for snap in all_cached_fin.values()
            if (as_of.date() - snap.report_period_end.date()).days <= policy.financial_max_age_days
        )
        effective_fresh = min(fresh_updated_count, valid_period_count)
        threshold = max(1, min(2000, int(len(securities_by_code) * 0.5)))
        if effective_fresh >= threshold:
            return 0

        # In production (no injected AKShare test mock) or when datacenter client
        # is explicitly provided, fetch full-market latest quarterly financials
        # directly from datacenter-web (~3-5s for 5,500+ companies, zero push2 WAF).
        use_datacenter_first = (
            self._clients.datacenter_financial_client is not None
            or not self._akshare_injected
        )
        if use_datacenter_first:
            try:
                if self._clients.datacenter_financial_client is not None:
                    dc_res = self._clients.datacenter_financial_client(
                        as_of=as_of,
                        checked_at=checked_at,
                        known_codes=set(securities_by_code.keys()),
                    )
                else:
                    from finscope.services.eastmoney_datacenter_financial import (
                        fetch_market_financials_batch,
                    )

                    dc_res = _call_with_timeout(
                        lambda: fetch_market_financials_batch(
                            as_of=as_of,
                            checked_at=checked_at,
                            known_codes=set(securities_by_code.keys()),
                        ),
                        90.0,
                    )
                if dc_res is not None and dc_res.snapshots:
                    used_providers.append("EastmoneyDatacenter·财务报表")
                    self.repository.upsert_sources([dc_res.source])
                    return self.repository.save_financial_snapshots_batch(dc_res.snapshots)
            except Exception:
                pass

        ak = self._akshare()
        if ak is None or not hasattr(ak, "stock_yjbb_em"):
            return 0

        yjbb_rows: list[dict[str, Any]] = []
        chosen_period: str | None = None
        for period in _candidate_financial_periods(as_of):
            try:
                frame = _call_with_timeout(lambda p=period: ak.stock_yjbb_em(date=p), 18.0)
                candidate = frame.to_dict("records")
            except Exception:
                candidate = []
            if candidate:
                yjbb_rows = candidate
                chosen_period = period
                break

        if not yjbb_rows or chosen_period is None:
            return 0

        debt_by_code: dict[str, float] = {}
        if hasattr(ak, "stock_zcfz_em"):
            try:
                zcfz_frame = _call_with_timeout(lambda: ak.stock_zcfz_em(date=chosen_period), 18.0)
                for row in zcfz_frame.to_dict("records"):
                    code = _normalize_ts_code(row.get("股票代码") or row.get("代码"))
                    debt = _safe_float(row.get("资产负债率"))
                    if code and debt is not None:
                        debt_by_code[code] = debt
            except Exception:
                pass

        used_providers.append("AKShare·业绩报表")
        report_end = datetime.strptime(chosen_period, "%Y%m%d")
        source_id = f"akshare-yjbb-batch-{chosen_period}-{checked_at:%Y%m%d}"
        self.repository.upsert_sources([
            SourceReference(
                source_id=source_id,
                source_type="financial",
                title=f"东方财富全市场财务报表 ({chosen_period})",
                published_at=checked_at,
                excerpt=f"单次全市场财报横截面同步，报告期 {chosen_period}，覆盖 {len(yjbb_rows)} 家公司。",
            )
        ])

        snapshots: dict[str, FinancialSnapshot] = {}
        for row in yjbb_rows:
            code = _normalize_ts_code(row.get("股票代码") or row.get("代码"))
            if not code or (securities_by_code and code not in securities_by_code):
                continue
            rev_yoy = _safe_float(row.get("营业总收入-同比增长") or row.get("营业收入-同比增长"))
            np_yoy = _safe_float(row.get("净利润-同比增长") or row.get("归母净利润-同比增长"))
            roe = _safe_float(row.get("净资产收益率"))
            ocf = _safe_float(row.get("每股经营现金流量"))
            debt = debt_by_code.get(code)
            if debt is None:
                debt = _safe_float(row.get("资产负债率"))
            pub_dt = _parse_date_text(row.get("最新公告日期")) or report_end
            if all(v is None for v in (rev_yoy, np_yoy, roe, ocf, debt)):
                continue
            snapshots[code] = FinancialSnapshot(
                report_period_end=report_end,
                published_at=pub_dt,
                source_id=source_id,
                revenue_yoy=rev_yoy,
                net_profit_yoy=np_yoy,
                roe=roe,
                operating_cashflow=ocf,
                operating_cashflow_unit="per_share_cny" if ocf is not None else "unknown",
                debt_to_asset=debt,
                gross_profit_margin=_safe_float(row.get("销售毛利率")),
                source_verified=True,
            )

        return self.repository.save_financial_snapshots_batch(snapshots)

    def _score_full_market_and_materialize(
        self,
        *,
        securities_by_code: dict[str, Security],
        spot_quotes: dict[str, _SpotQuote],
        hot_ranks: dict[str, int],
        market_as_of: datetime | None,
        now: datetime,
    ) -> tuple[int, int, datetime | None]:
        policy = ScorePolicy()
        score_as_of = market_as_of if (market_as_of is not None and market_as_of <= now) else now

        # 6 bulk queries for the entire 5,300-stock market (380d covers full 250-bar low-vol window)
        bars_by_code = self.repository.get_recent_daily_bars_bulk(score_as_of - timedelta(days=380))
        industries = self.repository.list_all_industry_profiles()
        financials = self.repository.list_all_financial_snapshots()
        valuations = self.repository.list_all_valuation_snapshots()
        risks = self.repository.list_all_risk_snapshots()
        events_by_code = self.repository.list_all_verified_events_recent(score_as_of - timedelta(days=35))
        penalties_by_code = self.repository.list_all_verified_risk_penalties()

        from finscope.research.strategy_registry import get_builtin_strategy_for_style

        try:
            active_strategy = get_builtin_strategy_for_style("balanced")
        except Exception:
            active_strategy = None

        all_codes = sorted(set(securities_by_code) | set(bars_by_code))
        scorecards: list[ResearchScorecard] = []
        for code in all_codes:
            bars = bars_by_code.get(code, [])
            profile = industries.get(code)
            financial = financials.get(code)
            valuation = valuations.get(code)
            risk_snap = risks.get(code)
            events = events_by_code.get(code, [])
            penalties = penalties_by_code.get(code, [])
            if not bars and financial is None and valuation is None and risk_snap is None:
                continue
            industry_kind = (
                profile.industry_kind
                if profile is not None and profile.source_verified
                else IndustryKind.UNKNOWN
            )
            additional_sources = [
                *(profile.source_id for _ in (0,) if profile is not None and profile.source_verified),
                *(financial.source_id for _ in (0,) if financial is not None),
                *(valuation.source_ids if valuation is not None else ()),
                *(item.source_id for item in events if item.verified),
                *(item.source_id for item in penalties),
                *(risk_snap.source_ids if risk_snap is not None else ()),
            ]
            uncovered_risks = [
                item.summary for item in (risk_snap.checks if risk_snap else ())
                if item.status.value in {"not_covered", "unavailable", "stale", "invalid"}
            ]
            if risk_snap is None:
                uncovered_risks = ["ST/退市风险未覆盖", "业绩预亏或大幅下修未覆盖", "重大负面公告未覆盖"]
            if not penalties:
                uncovered_risks.append("可扣分软风险未覆盖")
            card = build_scorecard(
                ts_code=code,
                as_of=score_as_of,
                industry_kind=industry_kind,
                bars=bars,
                financial_snapshot=financial,
                hard_risks=list(risk_snap.active_flags) if risk_snap else None,
                style=ResearchStyle.BALANCED,
                policy=policy,
                additional_source_ids=additional_sources,
                uncovered_risks=uncovered_risks,
                valuation_snapshot=valuation,
                verified_events=events,
                verified_risk_penalties=penalties,
                strategy=active_strategy,
            )
            scorecards.append(card)

        if scorecards:
            self.repository.save_scorecards(scorecards)

        total_rows, scored_rows = rebuild_screener_from_cache(
            self.repository,
            spot_quotes=spot_quotes,
            hot_ranks=hot_ranks,
            now=now,
            bars_by_code=bars_by_code,
        )
        return total_rows, scored_rows, score_as_of

    def _enrich_hot_stocks_with_scores(self, *, now: datetime) -> None:
        """Attach newly computed deterministic score/rating/risk to popularity/amount/gainers."""

        page = self.repository.query_screener(scope="all", page=1, page_size=200)
        # Look up exact rows for hot stock codes via direct query
        hot = self.repository.list_hot_stocks(limit=30)
        needed_codes = {
            item.ts_code
            for cat in ("popularity", "amount", "gainers")
            for item in hot.get(cat, [])
        }
        if not needed_codes:
            return
        # Fetch matching screener rows cleanly
        by_code = {row.ts_code: row for row in page.items if row.ts_code in needed_codes}
        missing = needed_codes - set(by_code)
        if missing:
            for code in missing:
                sub = self.repository.query_screener(scope="all", query=code, page=1, page_size=5)
                for row in sub.items:
                    if row.ts_code == code:
                        by_code[code] = row
                        break

        for cat in ("popularity", "amount", "gainers"):
            items = hot.get(cat, [])
            if not items:
                continue
            enriched = []
            for item in items:
                snap = by_code.get(item.ts_code)
                if snap is None:
                    enriched.append(item)
                    continue
                enriched.append(
                    replace(
                        item,
                        industry_name=item.industry_name or snap.industry_name,
                        latest_price=item.latest_price if item.latest_price is not None else snap.latest_price,
                        change_percent=item.change_percent if item.change_percent is not None else snap.change_percent,
                        amount=item.amount if item.amount is not None else snap.amount,
                        score=snap.score,
                        rating=snap.rating,
                        hard_risk_triggered=snap.hard_risk_triggered,
                        risk_label=snap.risk_label,
                        risk_tone=snap.risk_tone,
                        updated_at=now,
                    )
                )
            self.repository.replace_hot_stocks(cat, enriched)


class WarmupCoordinator:
    """Process-local single-flight coordinator for startup/manual fast warmup."""

    def __init__(
        self,
        *,
        repository_factory: Callable[[], SQLiteRepository],
        settings: Settings,
        clients_factory: Callable[[], MarketBatchClients] | None = None,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._repository_factory = repository_factory
        self._settings = settings
        self._clients_factory = clients_factory or MarketBatchClients
        self._now = now
        self._lock = Lock()
        self._running = False
        self._status = WarmupStatus(
            state="idle",
            stage="idle",
            stage_label="等待数据检查",
            progress_percent=0,
        )

    def status(self) -> WarmupStatus:
        with self._lock:
            return self._status

    def _set_status(self, new_status: WarmupStatus) -> None:
        with self._lock:
            self._status = new_status

    def is_cache_fresh(self, repository: SQLiteRepository) -> tuple[bool, int, int, str | None]:
        """Check if local screener, financials, and valuations cover today's market cleanly."""

        page = repository.query_screener(scope="all", page=1, page_size=1)
        total = int(page.summary.get("total_count") or 0)
        scored = int(page.summary.get("scored_count") or 0)
        latest_as_of_raw = page.summary.get("latest_as_of")
        latest_str = str(latest_as_of_raw) if latest_as_of_raw else None
        if total < 200 or scored < 200 or not latest_str:
            return False, total, scored, latest_str
        parsed = _parse_date_text(latest_str)
        if parsed is None:
            return False, total, scored, latest_str
        age_days = (self._now().date() - parsed.date()).days
        # Fresh if synced within 1 day on weekdays (or 3 days across weekend)
        max_fresh = 3 if self._now().weekday() in {0, 5, 6} else 1
        if not (0 <= age_days <= max_fresh):
            return False, total, scored, parsed.date().isoformat()

        # Verify fundamental & valuation coverage are not missing or expired;
        # otherwise nearly every stock gets capped at WATCH ("观望").
        policy = ScorePolicy()
        min_expected = min(200, int(scored * 0.4))
        try:
            financials = repository.list_all_financial_snapshots()
            valid_fin = sum(
                1
                for snap in financials.values()
                if (parsed.date() - snap.report_period_end.date()).days <= policy.financial_max_age_days
            )
            if valid_fin < min_expected:
                return False, total, scored, parsed.date().isoformat()

            valuations = repository.list_all_valuation_snapshots()
            valid_val = sum(
                1
                for val in valuations.values()
                if val.source_verified
                and 0 <= (parsed.date() - val.as_of.date()).days <= policy.valuation_max_age_days
                and (val.industry_pe_percentile is not None or val.industry_pb_percentile is not None)
            )
            if valid_val < min_expected:
                return False, total, scored, parsed.date().isoformat()
        except Exception:
            return False, total, scored, parsed.date().isoformat()

        return True, total, scored, parsed.date().isoformat()

    def trigger_if_needed(self) -> WarmupStatus:
        """Called during FastAPI startup; fast-returns ready if cache is fresh."""

        try:
            repo = self._repository_factory()
            fresh, total, scored, latest_str = self.is_cache_fresh(repo)
        except Exception:
            fresh, total, scored, latest_str = False, 0, 0, None

        if fresh:
            ready = WarmupStatus(
                state="ready",
                stage="ready",
                stage_label="全市场数据已就绪",
                progress_percent=100,
                data_as_of=latest_str,
                covered_count=total,
                total_count=total,
                scored_count=scored,
                completed_at=self._now().isoformat(),
                updated_at=self._now().isoformat(),
            )
            self._set_status(ready)
            return ready
        return self.trigger_async(force=False)

    def trigger_async(self, *, force: bool = False) -> WarmupStatus:
        with self._lock:
            if self._running:
                return self._status
            self._running = True
            now_iso = self._now().isoformat()
            self._status = WarmupStatus(
                state="syncing",
                stage="directory_and_spot",
                stage_label="正在启动全市场极速预热…",
                progress_percent=5,
                started_at=now_iso,
                updated_at=now_iso,
            )
            initial = self._status

        Thread(
            target=self._execute_locked,
            kwargs={"force": force},
            daemon=True,
            name="finscope-fast-warmup",
        ).start()
        return initial

    def run_sync(self, *, force: bool = False) -> WarmupStatus:
        with self._lock:
            if self._running:
                return self._status
            self._running = True
            now_iso = self._now().isoformat()
            self._status = WarmupStatus(
                state="syncing",
                stage="directory_and_spot",
                stage_label="正在启动全市场极速预热…",
                progress_percent=5,
                started_at=now_iso,
                updated_at=now_iso,
            )
        return self._execute_locked(force=force)

    def _execute_locked(self, *, force: bool = False) -> WarmupStatus:
        started_iso = self._status.started_at or self._now().isoformat()
        try:
            repo = self._repository_factory()
            if not force:
                # Immediately materialize any existing cached scorecards before network calls
                rebuild_screener_from_cache(repo, now=self._now())
            service = FastMarketSyncService(
                repo, self._settings, clients=self._clients_factory(), now=self._now,
            )
            summary = service.run(on_progress=self._set_status)
            finished_iso = self._now().isoformat()
            final_state: Literal["ready", "offline_cached"] = (
                "ready" if summary.used_providers else "offline_cached"
            )
            final_label = (
                "全市场数据已就绪"
                if final_state == "ready"
                else "当前展示本地缓存快照（外部数据源暂未连接）"
            )
            final = WarmupStatus(
                state=final_state,
                stage="ready",
                stage_label=final_label,
                progress_percent=100,
                data_as_of=summary.data_as_of.date().isoformat() if summary.data_as_of else None,
                covered_count=summary.covered_count,
                total_count=summary.total_count,
                scored_count=summary.scored_count,
                started_at=started_iso,
                completed_at=finished_iso,
                updated_at=finished_iso,
                error_code=None,
            )
        except Exception:
            finished_iso = self._now().isoformat()
            final = WarmupStatus(
                state="failed",
                stage="failed",
                stage_label="自动预热未完成，保留已有本地缓存",
                progress_percent=0,
                started_at=started_iso,
                completed_at=finished_iso,
                updated_at=finished_iso,
                error_code="warmup_sync_failed",
            )
        with self._lock:
            self._status = final
            self._running = False
            return final
