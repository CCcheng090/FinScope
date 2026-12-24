"""Adapters for explicitly requested refresh, scan, and LLM research actions.

This module is intentionally the only browser-facing write adapter.  It does
not change score policy or risk rules: it delegates to the already-audited
services and turns exceptions into stable, credential-safe outcome codes.
"""

from __future__ import annotations

from concurrent.futures import Future
from contextlib import contextmanager, nullcontext
from copy import copy
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from math import isfinite
from threading import BoundedSemaphore, Lock, Thread
from time import perf_counter
from typing import Any, Callable

from finscope.config import Settings
from finscope.services.research_telemetry import (
    elapsed, emit_research_timing, update_research_context,
)
from finscope.storage import DEFAULT_LOCAL_USER_ID, MarketRankingItem, SQLiteRepository


def _call_scoped(fn, *args, user_id: str = DEFAULT_LOCAL_USER_ID, **kwargs):
    if user_id != DEFAULT_LOCAL_USER_ID:
        return fn(*args, user_id=user_id, **kwargs)
    return fn(*args, **kwargs)


@dataclass(frozen=True, slots=True)
class ActionOutcome:
    operation: str
    status: str
    error_code: str | None = None
    details: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "status": self.status,
            "error_code": self.error_code,
            "details": self.details or {},
        }


WorkflowFactory = Callable[[], Any]
MarketSpotFetcher = Callable[[], Any]
MarketSpotFetchers = tuple[tuple[str, MarketSpotFetcher], ...]
MarketIndustriesFetcher = Callable[
    [tuple[str, ...], datetime], dict[str, tuple[str | None, str | None]]
]
MoneyFlowCollector = Callable[[str], Any]


# A timed-out caller never releases a slot on behalf of a still-running provider.
_ENRICHMENT_SLOTS = BoundedSemaphore(16)


def _submit_enrichment(fn, *args, nested=False) -> Future:
    future = Future()
    slots = _ENRICHMENT_SLOTS

    def run():
        try:
            future.set_result(fn(*args))
        except BaseException as exc:
            future.set_exception(exc)

    if not slots.acquire(blocking=False):
        if nested:
            # Reuse the parent's slot instead of waiting for another worker.
            run()
        else:
            future.set_exception(TimeoutError("Enrichment capacity exhausted"))
        return future

    def worker():
        try:
            run()
        finally:
            slots.release()

    try:
        Thread(target=worker, name="finscope-prebrief", daemon=True).start()
    except RuntimeError as exc:
        slots.release()
        future.set_exception(exc)
    return future


class _EnrichmentCommitFence:
    """Serialize snapshot closure with the last admitted database commit."""

    def __init__(self, deadline: float):
        self.lock = Lock()
        self.deadline = deadline
        self.closed = False
        self.committed_any = False

    def close(self) -> None:
        with self.lock:
            self.closed = True


class _DeadlineConnection:
    """Fence explicit repository commits, including transactions opened before expiry."""

    def __init__(self, connection, fence: _EnrichmentCommitFence):
        self._connection = connection
        self._fence = fence

    def __getattr__(self, name):
        return getattr(self._connection, name)

    def commit(self):
        fence = self._fence
        with fence.lock:
            if fence.closed or perf_counter() >= fence.deadline:
                self._connection.rollback()
                raise TimeoutError("Research enrichment expired")
            self._connection.commit()
            fence.committed_any = True


def _deadline_repository(repository: SQLiteRepository, fence: _EnrichmentCommitFence) -> SQLiteRepository:
    # Use a private facade so nested refresh services inherit the same deadline
    # without changing the adapter or connection policy of concurrent requests.
    @contextmanager
    def guarded_connection():
        if fence.closed or perf_counter() >= fence.deadline:
            raise TimeoutError("Research enrichment expired")
        with repository._connection() as connection:
            yield _DeadlineConnection(connection, fence)

    scoped = copy(repository)
    scoped._connection = guarded_connection
    return scoped


class ActionService:
    """Perform only actions explicitly selected by a user through POST."""

    def __init__(
        self,
        repository: SQLiteRepository,
        settings: Settings,
        *,
        user_id: str = DEFAULT_LOCAL_USER_ID,
        workflow_factory: WorkflowFactory | None = None,
        market_spot_fetcher: MarketSpotFetcher | None = None,
        market_spot_fetchers: MarketSpotFetchers | None = None,
        market_industries_fetcher: MarketIndustriesFetcher | None = None,
        money_flow_collector: Callable[..., Any] | None = None,
    ) -> None:
        self.repository = repository
        self._failed_recalculations: set[str] = set()
        self._research_deadlines: dict[str, tuple[float, bool]] = {}
        self.settings = settings
        self.user_id = user_id or DEFAULT_LOCAL_USER_ID
        self._allow_custom = True
        if settings.auth_required and self.user_id != DEFAULT_LOCAL_USER_ID:
            self._allow_custom = getattr(repository.get_user_by_id(self.user_id), "role", None) == "admin"
        self._workflow_factory = workflow_factory
        self._market_spot_fetcher = market_spot_fetcher
        self._market_spot_fetchers = market_spot_fetchers
        self._market_industries_fetcher = market_industries_fetcher
        self.money_flow_collector = money_flow_collector

    def run_cache_scan(self) -> ActionOutcome:
        """Run the manual SQLite-only watchlist scan without providers or LLM."""

        from finscope.services.scheduled_scan import (
            WATCHLIST_CACHE_MANUAL_SCOPE,
            run_scheduled_cache_scan,
        )

        try:
            result = run_scheduled_cache_scan(
                self.repository,
                scope=WATCHLIST_CACHE_MANUAL_SCOPE,
                cache_max_age_days=self.settings.scheduled_scan_cache_max_age_days,
                stale_lease_after=timedelta(
                    minutes=self.settings.scheduled_scan_stale_lease_minutes
                ),
            )
        except (TypeError, ValueError):
            return ActionOutcome("cache_scan", "failed", "invalid_cache_scan_request")
        except Exception:
            return ActionOutcome("cache_scan", "failed", "cache_scan_failed")
        return ActionOutcome(
            "cache_scan",
            result.status,
            result.error_code,
            {
                "run_id": result.run.run_id if result.run else None,
                "scanned_count": result.run.scanned_count if result.run else 0,
                "candidate_count": result.run.candidate_count if result.run else 0,
            },
        )

    def recompute_cache_scores(self) -> ActionOutcome:
        """Explicitly rebuild scorecards from SQLite facts without notifications."""

        from finscope.services.scheduled_scan import recalculate_watchlist_from_cache

        try:
            result = recalculate_watchlist_from_cache(
                self.repository,
                cache_max_age_days=self.settings.scheduled_scan_cache_max_age_days,
            )
        except (TypeError, ValueError):
            return ActionOutcome("cache_recompute", "failed", "invalid_cache_scan_request")
        except Exception:
            return ActionOutcome("cache_recompute", "failed", "cache_scan_failed")
        return ActionOutcome(
            "cache_recompute",
            result.status,
            result.error_code,
            {
                "scanned_count": len(result.scan_result.scorecards) if result.scan_result else 0,
                "candidate_count": (
                    sum(card.deep_research_eligible for card in result.scan_result.scorecards)
                    if result.scan_result else 0
                ),
                "notifications_created": 0,
            },
        )

    def _resolve_stock_entry(self, ts_code: str):
        """Resolve a security from watchlist first, then full market directory."""

        from finscope.watchlist import WatchlistEntry

        try:
            return _call_scoped(
                self.repository.get_watchlist_entry, ts_code, user_id=self.user_id,
            )
        except KeyError:
            pass
        getter = getattr(self.repository, "get_security", None)
        if callable(getter):
            security = getter(ts_code)
            if security is not None:
                return WatchlistEntry(ts_code=security.ts_code, name=security.name, enabled=True)
        return None

    def refresh_stock(self, ts_code: str) -> ActionOutcome:
        """Synchronize one locally known stock using configured or free sources; never calls LLM."""

        entry = self._resolve_stock_entry(ts_code)
        if entry is None:
            return ActionOutcome("refresh", "not_found", "watchlist_stock_not_found")
        try:
            daily = self._refresh_daily(entry.ts_code, entry.name)
            if isinstance(self.repository, SQLiteRepository):
                from concurrent.futures import ThreadPoolExecutor

                with ThreadPoolExecutor(max_workers=3, thread_name_prefix="finscope-stock-refresh") as pool:
                    fin_future = pool.submit(self._refresh_financial, entry.ts_code)
                    mkt_future = pool.submit(self._refresh_market_facts, entry.ts_code, watchlist_name=entry.name)
                    risk_future = pool.submit(self._refresh_soft_risk_facts, entry.ts_code)
                    financial = fin_future.result()
                    market = mkt_future.result()
                    soft_risk = risk_future.result()
            else:
                financial = self._refresh_financial(entry.ts_code)
                market = self._refresh_market_facts(entry.ts_code, watchlist_name=entry.name)
                soft_risk = self._refresh_soft_risk_facts(entry.ts_code)
        except Exception:
            return ActionOutcome("refresh", "failed", "provider_request_failed")
        if daily["status"] != "succeeded":
            return ActionOutcome("refresh", "failed", str(daily.get("error_code") or "provider_request_failed"))
        try:
            self._recalculate_refreshed_scorecard(entry)
            self._sync_single_screener_row(entry)
        except Exception:
            return ActionOutcome("refresh", "failed", "scorecard_recalculation_failed")
        return ActionOutcome(
            "refresh",
            "succeeded",
            details={
                "daily": daily, "financial": financial, "market": market,
                "soft_risk": soft_risk,
                "scorecard_recalculated": True,
            },
        )

    def _sync_single_screener_row(self, entry) -> None:
        """Refresh one stock's screener snapshot row after an explicit refresh."""

        if not hasattr(self.repository, "bulk_upsert_screener_snapshots"):
            return
        from finscope.research.scoring import RATING_LABELS
        from finscope.services.fast_market_sync import _candidate_risk_summary, _card_reason
        from finscope.storage import ScreenerSnapshotRow

        cards = [c for c in self.repository.list_latest_scorecards() if c.ts_code == entry.ts_code]
        if not cards:
            return
        card = max(cards, key=lambda item: item.as_of)
        ind = self._cached_research_value("get_industry_profile", entry.ts_code)
        val = self._cached_research_value("get_valuation_snapshot", entry.ts_code)
        risk_snap = self._cached_research_value("get_risk_snapshot", entry.ts_code)
        risk_label, risk_tone, risk_wording = _candidate_risk_summary(card, risk_snap)
        in_watchlist = False
        try:
            wl = self.repository.get_watchlist_entry(entry.ts_code)
            in_watchlist = bool(wl.enabled)
        except KeyError:
            in_watchlist = False
        csi300_codes = {
            m.ts_code for m in self._cached_research_list("list_csi300_constituents", entry.ts_code)
        } if False else {
            m.ts_code for m in getattr(self.repository, "list_csi300_constituents", lambda: [])()
        }
        now = datetime.now()
        self.repository.bulk_upsert_screener_snapshots([
            ScreenerSnapshotRow(
                ts_code=entry.ts_code,
                name=entry.name,
                industry_name=ind.industry_name if ind else (val.industry_name if val else None),
                latest_price=None,
                change_percent=None,
                turnover_rate=None,
                volume=None,
                amount=None,
                pe_ttm=val.pe_ttm if val else None,
                pb=val.pb if val else None,
                hot_rank=None,
                is_csi300=entry.ts_code in csi300_codes,
                in_watchlist=in_watchlist,
                score=card.score,
                rating=RATING_LABELS[card.rating],
                coverage_rate=card.coverage_rate,
                hard_risk_triggered=card.hard_risk_triggered,
                risk_penalty=card.risk_penalty,
                risk_label=risk_label,
                risk_tone=risk_tone,
                risk_qualified_wording=risk_wording,
                reason=_card_reason(card),
                data_gaps=tuple(card.data_gaps),
                as_of=card.as_of,
                updated_at=now,
                technical_score=card.factor_scores.get("technical"),
                fundamental_score=card.factor_scores.get("fundamental"),
                valuation_score=card.factor_scores.get("valuation"),
                event_delta=float(card.factor_details.get("event", {}).get("delta") or 0.0),
                technical_rating=(
                    str(card.factor_details.get("technical", {}).get("tv_rating"))
                    if card.factor_details.get("technical", {}).get("tv_rating") is not None
                    else None
                ),
            )
        ])

    def refresh_csi300_constituent(self, ts_code: str, name: str):
        """Refresh one verified CSI 300 constituent without watchlist membership.

        This is deliberately a worker callback, not a browser-facing action:
        the CSI 300 dispatcher already received the explicit user request.  It
        reuses the same audited provider refresh helpers as one-stock refresh,
        then recomputes only the local deterministic scorecard.  It never
        calls an LLM and never adds the constituent to the user's watchlist.
        """

        from finscope.services.csi300_cache_refresh import Csi300RefreshOneResult
        from finscope.watchlist import WatchlistEntry

        if not self.settings.has_tushare_token:
            return Csi300RefreshOneResult.failed("provider_not_configured")
        entry = WatchlistEntry(ts_code=ts_code, name=name)
        try:
            daily = self._refresh_daily(ts_code, name)
        except Exception:
            return Csi300RefreshOneResult.failed("provider_request_failed")
        if daily.get("status") != "succeeded":
            return Csi300RefreshOneResult.failed(
                str(daily.get("error_code") or "provider_request_failed")
            )
        try:
            financial = self._refresh_financial(ts_code)
            self._refresh_market_facts(ts_code, watchlist_name=name)
            self._refresh_soft_risk_facts(ts_code)
        except Exception:
            return Csi300RefreshOneResult.failed("provider_request_failed")

        states = {
            "daily": "succeeded",
            "financial": self._financial_refresh_state(financial),
            "industry": self._cached_domain_state(ts_code, "industry"),
            "valuation": self._cached_domain_state(ts_code, "valuation"),
            "risk": self._cached_domain_state(ts_code, "hard_risk"),
        }
        try:
            self._recalculate_refreshed_scorecard(entry)
        except Exception:
            return Csi300RefreshOneResult(
                status="partial", domain_states=states,
                scorecard_recalculated=False, error_code="scorecard_recalculation_failed",
            )
        outcome_status = (
            "succeeded"
            if all(state in {"succeeded", "available"} for state in states.values())
            else "partial"
        )
        return Csi300RefreshOneResult(
            status=outcome_status,
            domain_states=states,
            scorecard_recalculated=True,
            error_code=None if outcome_status == "succeeded" else "data_incomplete",
        )

    @staticmethod
    def _financial_refresh_state(financial: dict[str, Any]) -> str:
        cache_state = financial.get("cache_state")
        if cache_state == "refreshed":
            return "succeeded"
        if cache_state == "fresh_cache":
            return "available"
        if cache_state == "stale_cache":
            return "partial"
        return "unavailable"

    def _cached_domain_state(self, ts_code: str, domain: str) -> str:
        """Convert retained source statuses into a conservative ledger state."""

        try:
            statuses = self.repository.list_source_statuses(ts_code)
        except Exception:
            return "data_missing"
        matching = [
            item for item in statuses
            if getattr(getattr(item, "domain", None), "value", None) == domain
        ]
        if any(getattr(getattr(item, "availability", None), "value", None) == "available" for item in matching):
            return "available"
        if any(getattr(getattr(item, "availability", None), "value", None) == "stale" for item in matching):
            return "partial"
        if matching:
            return "unavailable"
        return "data_missing"

    def _recalculate_refreshed_scorecard(self, entry) -> None:
        """Rebuild only the refreshed stock's deterministic card from SQLite facts.

        The preceding refresh is an explicit provider request.  This follow-up
        deliberately reads local cache only, so old provider failures cannot
        remain as misleading scorecard gaps after a verified fallback succeeds.
        """

        from finscope.services.research_scan import scan_watchlist_from_cache
        from finscope.services.strategy_shadow_diff import ScoringStrategyService

        try:
            active_strategy = ScoringStrategyService(self.repository).resolve_active()
        except Exception:
            active_strategy = None

        active_entry = entry.model_copy(update={"enabled": True}) if hasattr(entry, "model_copy") else entry
        scan_watchlist_from_cache(
            self.repository,
            [active_entry],
            strategy=active_strategy,
            emit_notifications=False,
        )

    def _refresh_peer_industry_universe(self, *, checked_at: datetime) -> int:
        """Persist one unified CSRC industry directory for peer matching.

        This work is allowed only inside the user-triggered refresh path.  A
        recent complete directory is retained rather than fetched repeatedly.
        """

        try:
            list_profiles = getattr(
                self.repository,
                "list_verified_peer_industry_profiles",
                self.repository.list_verified_industry_profiles,
            )
            existing = list_profiles()
        except AttributeError:
            return 0
        if len(existing) >= 1_000 and max(item.updated_at for item in existing) >= checked_at - timedelta(days=7):
            return 0
        try:
            from finscope.services.baostock_market_facts import BaostockMarketFactsProvider

            facts_by_code = BaostockMarketFactsProvider().fetch_all_industries(checked_at=checked_at)
        except Exception:
            return 0
        persisted = 0
        try:
            for facts in facts_by_code.values():
                if facts.sources:
                    self.repository.upsert_sources(facts.sources)
                for status in facts.statuses:
                    self.repository.save_source_status(status)
                if facts.industry is not None and facts.industry.source_verified:
                    save_profile = getattr(
                        self.repository,
                        "save_peer_industry_profile",
                        self.repository.save_industry_profile,
                    )
                    save_profile(facts.industry)
                    persisted += 1
        except Exception:
            return 0
        return persisted

    def refresh_intraday(self, ts_code: str, *, period: str, session_date: date | None) -> ActionOutcome:
        """Fetch one intraday session only after the user explicitly requests it."""

        entry = self._resolve_stock_entry(ts_code)
        if entry is None:
            return ActionOutcome("intraday_refresh", "not_found", "watchlist_stock_not_found")
        from finscope.services.intraday_refresh import IntradayRefreshService

        result = IntradayRefreshService(self.repository).refresh(
            ts_code, period=period, session_date=session_date,
        )
        if result.state != "available":
            return ActionOutcome("intraday_refresh", "failed", result.error_code)
        return ActionOutcome(
            "intraday_refresh", "succeeded", details={"bars_written": result.bars_written},
        )

    def generate_research(
        self, ts_code: str, *, enrich_if_needed: bool = False,
        job_id: str | None = None, quota_reference: str | None = None,
    ) -> ActionOutcome:
        """Build a frozen scorecard context, then run and persist one LLM brief."""

        entry = self._resolve_stock_entry(ts_code)
        if entry is None:
            return ActionOutcome("research", "not_found", "watchlist_stock_not_found")
        if not self.settings.can_use_llm:
            return ActionOutcome("research", "unavailable", "llm_not_configured")
        if enrich_if_needed:
            # Fast full-market warmup intentionally defers per-stock financial statements,
            # official CNINFO announcements/news, and soft-risk checks. Enrich any missing
            # domain on demand right before LLM synthesis (works even with free sources only).
            failure = self._enrich_stock_before_research(entry)
            if failure is not None:
                return failure
        # The worker also enriches separately under a lock on this job's service.
        if entry.ts_code in self._failed_recalculations:
            return ActionOutcome("research", "failed", "scorecard_recalculation_failed")
        cards = [card for card in self.repository.list_latest_scorecards() if card.ts_code == ts_code]
        if not cards:
            return ActionOutcome("research", "unavailable", "scorecard_missing")
        scorecard = max(cards, key=lambda item: item.as_of)
        try:
            from finscope.services.scorecard_research import build_scorecard_research_context
            from finscope.services.technical_research_facts import build_technical_research_evidence
            from finscope.services.fundamental_research_facts import build_fundamental_research_evidence
            from finscope.services.news_research_facts import build_news_research_evidence

            bars = self.repository.get_daily_bars(ts_code)
            checked_at = datetime.now()
            money_start = perf_counter()
            money_flow = self._collect_research_money_flow(
                ts_code, checked_at=checked_at,
                reference_as_of=max((bar.traded_at for bar in bars), default=None),
            )
            money_ms = elapsed(money_start)
            context_start = perf_counter()
            daily_source_ids = tuple(dict.fromkeys(bar.source_id for bar in bars))
            try:
                if isinstance(self.repository, SQLiteRepository):
                    daily = self.repository.get_sources_map(daily_source_ids)
                    daily_sources = tuple(daily[sid] for sid in daily_source_ids if sid in daily)
                else:
                    daily_sources = tuple(self.repository.get_sources(list(daily_source_ids)))
            except (AttributeError, KeyError, TypeError, ValueError):
                daily_sources = ()
            resolved_daily_ids = {source.source_id for source in daily_sources}
            technical_evidence = build_technical_research_evidence(
                ts_code, bars, money_flow=money_flow, daily_sources=daily_sources,
                unresolved_daily_source_ids=tuple(
                    source_id for source_id in daily_source_ids if source_id not in resolved_daily_ids
                ),
                security_name=entry.name,
            )
            # Build packets from cached records first. Only an explicit prebrief
            # request with remaining time may supplement these frozen inputs.
            financial = self._cached_research_value("get_financial_snapshot", ts_code)
            valuation = self._cached_research_value("get_valuation_snapshot", ts_code)
            industry = self._cached_research_value("get_industry_profile", ts_code)
            statuses = self._cached_research_list("list_source_statuses", ts_code)
            events = (
                self.repository.list_verified_events(ts_code, limit=500)
                if isinstance(self.repository, SQLiteRepository)
                else self._cached_research_list("list_verified_events", ts_code)
            )
            referenced_source_ids = tuple(dict.fromkeys(
                source_id
                for source_id in (
                    *((financial.source_id,) if financial is not None else ()),
                    *(getattr(valuation, "source_ids", ()) if valuation is not None else ()),
                    *((industry.source_id,) if industry is not None else ()),
                    *(getattr(event, "source_id", "") for event in events),
                    *(source_id for status in statuses for source_id in getattr(status, "source_ids", ())),
                )
                if source_id
            ))
            try:
                if isinstance(self.repository, SQLiteRepository):
                    resolved = self.repository.get_sources_map(referenced_source_ids)
                    cached_sources = tuple(resolved[sid] for sid in referenced_source_ids if sid in resolved)
                else:
                    cached_sources = tuple(self.repository.get_sources(list(referenced_source_ids)))
            except (AttributeError, KeyError, TypeError, ValueError):
                cached_sources = ()
            fundamental_evidence = build_fundamental_research_evidence(
                ts_code=ts_code, financial=financial, valuation=valuation,
                industry=industry, statuses=statuses, sources=cached_sources,
                as_of=checked_at,
            )
            news_evidence = build_news_research_evidence(
                ts_code=ts_code, events=events, sources=cached_sources,
                statuses=statuses, as_of=checked_at,
            )
            budget = self._research_deadlines.pop(ts_code, None)
            if budget:
                fundamental_evidence, news_evidence = self._supplement_packets(
                    ts_code, checked_at, budget, events, cached_sources, fundamental_evidence, news_evidence,
                )
            context = build_scorecard_research_context(
                self.repository, scorecard, entry.name, technical_evidence=technical_evidence,
                fundamental_evidence=fundamental_evidence, news_evidence=news_evidence,
            )
            emit_research_timing("context_built", money_flow_ms=money_ms,
                                 context_ms=elapsed(context_start), source_count=len(context.sources),
                                 cache_state="hit" if bars and financial and events else (
                                     "partial" if bars or financial or events else "miss"
                                 ))
            if job_id is not None:
                job = self.repository.get_research_job(job_id, user_id=self.user_id)
                if job is None or job.status != "running" or job.ts_code != ts_code:
                    return ActionOutcome("research", "aborted", "research_job_inactive")
            workflow = self._make_workflow()
            update_research_context(strategy_version=getattr(workflow, "strategy_version", None))
            brief = workflow.invoke(context.event, context.sources, boundary=context.boundary())
            from finscope.services.agent_strategies import AgentStrategyService

            effective_strategy = AgentStrategyService(
                self.repository, user_id=self.user_id, allow_custom=self._allow_custom,
            ).resolve_effective(
                fallback_pack_id=self.settings.agent_strategy_pack_id,
            )
            prompt_version = f"debate-v3-r{self.settings.llm_debate_rounds}@{effective_strategy.version_tag}"
            update_research_context(strategy_version=effective_strategy.version_tag)
            archive_start = perf_counter()
            run_id = _call_scoped(
                self.repository.save_scorecard_research_run,
                brief,
                context=context,
                model_name=self.settings.llm_model if self._allow_custom else "云端托管模型",
                prompt_version=prompt_version,
                user_id=self.user_id,
                job_id=job_id,
                quota_reference=quota_reference,
            )
            if run_id is None:
                return ActionOutcome("research", "aborted", "research_job_inactive")
        except Exception as exc:
            return ActionOutcome("research", "failed", self._research_error_code(exc))

        archive_ms = elapsed(archive_start)
        notification_start = perf_counter()
        # The archive and charge are already committed. Notification is best effort.
        notification_id = None
        try:
            notification = _call_scoped(
                self.repository.add_notification,
                ts_code=entry.ts_code,
                category="research",
                title="深度研究简报已成功生成",
                body=(
                    f"{entry.name}（{entry.ts_code}）的结构化研究简报已归档，"
                    "可在研究简报中查看。"
                ),
                dedupe_key=f"research-complete:{run_id}",
                user_id=self.user_id,
            )
            notification_id = notification.notification_id
            if job_id is not None:
                self.repository.update_research_job(job_id, notification_id=notification_id)
        except Exception:
            notification_id = None
        emit_research_timing("archive_committed", archive_ms=archive_ms,
                             notification_ms=elapsed(notification_start),
                             notification_ok=notification_id is not None, outcome="succeeded")
        return ActionOutcome(
            "research", "succeeded",
            details={"run_id": run_id, "notification_id": notification_id},
        )

    enrichment_budget_seconds = 18.0

    def _enrich_stock_before_research(self, entry) -> ActionOutcome | None:
        """Fill missing/stale daily, financial, event, valuation, and soft-risk facts before LLM synthesis."""

        from finscope.research.scoring import ScorePolicy

        now = datetime.now()
        policy = ScorePolicy()

        start = perf_counter()
        checked = start
        checks = {}
        daily_ok = True
        # Check which domains actually need enrichment (all fast SQLite reads)
        needs_daily = False
        try:
            bars = self.repository.get_daily_bars(entry.ts_code)
            if not bars:
                needs_daily = True
            else:
                latest_bar_dt = max(bar.traded_at for bar in bars)
                if (now.date() - latest_bar_dt.date()).days > policy.market_max_age_days:
                    needs_daily = True
        except Exception:
            daily_ok = False

        checks["daily"] = elapsed(checked)
        checked = perf_counter()
        needs_fin = False
        try:
            fin = self._cached_research_value("get_financial_snapshot", entry.ts_code)
            needs_fin = fin is None or bool(fin.missing_required_fields(as_of=now, policy=policy))
        except Exception:
            needs_fin = True

        checks["financial"] = elapsed(checked)
        checked = perf_counter()
        needs_market = False
        try:
            cached_events = self._cached_research_list("list_verified_events", entry.ts_code)
            has_official_ann = any(
                getattr(ev, "kind", None) in {"company_announcement", "official_announcement", "regulatory_announcement"}
                for ev in cached_events
            )
            ind = self._cached_research_value("get_industry_profile", entry.ts_code)
            val = self._cached_research_value("get_valuation_snapshot", entry.ts_code)
            val_stale = (
                val is None
                or getattr(val, "as_of", None) is None
                or (now.date() - val.as_of.date()).days > policy.valuation_max_age_days
                or (
                    getattr(val, "industry_pe_percentile", None) is None
                    and getattr(val, "industry_pb_percentile", None) is None
                )
            )
            risk_snap = self._cached_research_value("get_risk_snapshot", entry.ts_code)
            if not has_official_ann or ind is None or val_stale or risk_snap is None:
                needs_market = True
        except Exception:
            needs_market = True

        checks["market"] = elapsed(checked)
        checked = perf_counter()
        needs_soft_risk = False
        try:
            statuses = self._cached_research_list("list_source_statuses", entry.ts_code)
            covered_endpoints = {
                getattr(st, "endpoint", None)
                for st in statuses
                if getattr(getattr(st, "availability", None), "value", None) in {"available", "empty"}
            }
            if not {"individual_pledge", "shareholder_change", "share_float"}.issubset(covered_endpoints):
                needs_soft_risk = True
        except Exception:
            needs_soft_risk = True

        checks["soft_risk"] = elapsed(checked)
        worker = copy(self)
        tasks: list[tuple[str, Callable[[], Any]]] = []
        if needs_daily:
            tasks.append(("daily", lambda: worker._refresh_daily(entry.ts_code, entry.name)))
        if needs_fin:
            tasks.append(("financial", lambda: worker._refresh_financial(entry.ts_code)))
        if needs_market:
            tasks.append(("market", lambda: worker._refresh_market_facts(entry.ts_code, watchlist_name=entry.name)))
        if needs_soft_risk:
            tasks.append(("soft_risk", lambda: worker._refresh_soft_risk_facts(entry.ts_code)))

        missing = {name for name, _ in tasks}
        domains = {}
        for name in ("daily", "financial", "market", "soft_risk"):
            hit = name not in missing and (name != "daily" or daily_ok)
            domains[name] = dict(cache_hit=hit, duration_ms=checks[name], timed_out=False, ok=hit)

        def refresh(fn):
            began = perf_counter()
            try:
                if began >= deadline:
                    raise TimeoutError
                result = fn()
                if perf_counter() >= deadline:
                    raise TimeoutError
            except Exception as exc:
                return elapsed(began), False, isinstance(exc, TimeoutError) or perf_counter() >= deadline, False
            ok = not isinstance(result, dict) or (
                result.get("status") != "failed" and result.get("cache_state") != "none"
            )
            # Preserve the existing recalculation rule for any non-raising refresh.
            return elapsed(began), ok, False, True

        def record(name, result):
            duration, ok, timed_out, completed = result
            domains[name].update(duration_ms=checks[name] + duration, ok=ok, timed_out=timed_out)
            return completed

        changed = False
        deadline = perf_counter() + self.enrichment_budget_seconds
        if tasks:
            fence = _EnrichmentCommitFence(deadline)
            worker._enrichment_fence = fence
            if isinstance(self.repository, SQLiteRepository):
                worker.repository = _deadline_repository(self.repository, fence)
            try:
                futures = [(name, perf_counter(), _submit_enrichment(refresh, fn)) for name, fn in tasks]
                for name, submitted, fut in futures:
                    try:
                        remaining = max(0.0, deadline - perf_counter())
                        changed |= record(name, fut.result(timeout=remaining))
                    except TimeoutError:
                        domains[name].update(duration_ms=checks[name] + elapsed(submitted), ok=False, timed_out=True)
                    except Exception:
                        pass
            finally:
                fence.close()
            changed = changed or fence.committed_any

        self._research_deadlines[entry.ts_code] = (deadline, domains["market"]["timed_out"])
        recalc_start = perf_counter()
        try:
            if changed or entry.ts_code in self._failed_recalculations:
                changed = True
                try:
                    self._recalculate_refreshed_scorecard(entry)
                except Exception:
                    self._failed_recalculations.add(entry.ts_code)
                    return ActionOutcome("research", "failed", "scorecard_recalculation_failed")
                self._failed_recalculations.discard(entry.ts_code)
                try:
                    self._sync_single_screener_row(entry)
                except Exception:
                    pass
        finally:
            emit_research_timing("enrichment_summary", domains=domains,
                                 recalc_ms=elapsed(recalc_start) if changed else 0, total_ms=elapsed(start))
        return None

    def _supplement_packets(self, code, cutoff, budget, events, cached, financial, news):
        """Bounded, POST-only reads. Late workers have no repository write capability."""
        from finscope.services.announcement_text import read_document, select_documents
        from finscope.services.financial_comparison import fetch_series
        from finscope.services.fundamental_research_facts import _derived_source
        from finscope.services.news_research_facts import _derived_source as news_source

        deadline, market_timeout = budget
        deadline = min(deadline, perf_counter() + 5.0)
        docs = select_documents(code, events, cached, cutoff)
        tasks = {}
        gaps = []
        if market_timeout:
            gaps.append("本次市场补数超时，仅展示截止前已取得的记录")
        if deadline > perf_counter():
            for url, source in docs:
                tasks[source.source_id] = _submit_enrichment(read_document, code, url, source, deadline)

        period = financial.snapshot.reporting_period_end
        def compare(endpoint):
            import tushare
            client = tushare.pro_api(self.settings.tushare_token)
            result = fetch_series(client, endpoint, code, period, cutoff)
            return result if perf_counter() < deadline else None

        series = {}
        if (period and period <= cutoff and getattr(self.settings, "has_tushare_token", False)
                and deadline > perf_counter()):
            for endpoint in ("income", "fina_indicator", "cashflow"):
                series[endpoint] = _submit_enrichment(compare, endpoint)

        def collect(pending):
            rows = {}
            for key, future in pending.items():
                try:
                    value = future.result(timeout=max(0.0, deadline - perf_counter()))
                    if value is not None:
                        rows[key] = value
                except Exception:
                    # Provider-specific exceptions must never appear in an archive.
                    continue
            return rows

        texts = {s.source_id: s for s in collect(tasks).values()}
        comparisons = collect(series)
        if docs and len(texts) < len(docs):
            gaps.append(f"优先公告共{len(docs)}份，取得正文摘录{len(texts)}份，其余仅核对目录")
        if "income" not in comparisons:
            financial = replace(financial, data_gaps=(*financial.data_gaps,
                "缺少同口径两期归母金额，不能仅凭同比判定扭亏或减亏"))
        missing = [name for key, name in (("fina_indicator", "扣非净利润"), ("cashflow", "经营现金流"))
                   if key not in comparisons]
        if missing:
            financial = replace(financial, data_gaps=(*financial.data_gaps, "缺少同期对照：" + "、".join(missing)))
        snapshot = replace(financial.snapshot, data_gaps=financial.data_gaps)
        financial = replace(financial, raw_sources=(*financial.raw_sources, *comparisons.values()),
                            snapshot=snapshot, source=_derived_source(code, snapshot))
        if gaps or texts:
            counts = f"本次核验公告原文摘录{len(texts)}份。"
            updated = replace(news.snapshot, data_gaps=(*news.data_gaps, *gaps))
            summary = news_source(updated)
            news = replace(news, raw_sources=(*news.raw_sources, *texts.values()),
                           data_gaps=updated.data_gaps, snapshot=updated,
                           source=summary.model_copy(update={"excerpt": summary.excerpt + counts}))
        return financial, news

    def _cached_research_value(self, method_name: str, ts_code: str) -> Any | None:
        """Read one optional SQLite fact without falling back to a provider."""

        method = getattr(self.repository, method_name, None)
        if not callable(method):
            return None
        return method(ts_code)

    def _cached_research_list(self, method_name: str, ts_code: str) -> list[Any]:
        """Read an optional cached collection; provider access is forbidden."""

        method = getattr(self.repository, method_name, None)
        if not callable(method):
            return []
        try:
            return list(method(ts_code))
        except (KeyError, TypeError, ValueError):
            return []

    def _collect_research_money_flow(
        self, ts_code: str, *, checked_at: datetime, reference_as_of: datetime | None,
    ):
        """Use providers only from the explicit research action path."""

        from finscope.services.technical_research_facts import (
            AKShareMoneyFlowAdapter,
            MoneyFlowCollection,
            SinaMoneyFlowAdapter,
            TushareMoneyFlowAdapter,
            collect_money_flow,
        )

        if self.money_flow_collector is not None:
            try:
                result = self.money_flow_collector(ts_code, checked_at=checked_at)
            except Exception:
                return MoneyFlowCollection.uncovered(ts_code, checked_at, "资金流来源不可用")
            stale = (
                reference_as_of is not None and getattr(result, "as_of", None) is not None
                and (reference_as_of.date() - result.as_of.date()).days > 5
            )
            future = (
                reference_as_of is not None and getattr(result, "as_of", None) is not None
                and result.as_of.date() > reference_as_of.date()
            )
            if future:
                return MoneyFlowCollection.uncovered(
                    ts_code, checked_at,
                    f"{getattr(result, 'provider', None) or '资金流'}数据晚于缓存日线",
                )
            if stale:
                return MoneyFlowCollection.uncovered(
                    ts_code, checked_at,
                    f"{getattr(result, 'provider', None) or '资金流'}数据时效不足",
                )
            return result

        from finscope.services.http_resilience import DEFAULT_CIRCUIT_BREAKER

        tushare_adapter = None
        if self.settings.has_tushare_token and not DEFAULT_CIRCUIT_BREAKER.is_open("tushare:moneyflow"):
            try:
                import tushare
                tushare_adapter = TushareMoneyFlowAdapter(
                    client=tushare.pro_api(self.settings.tushare_token)
                )
            except Exception:
                tushare_adapter = None
        akshare_adapter = None
        if not DEFAULT_CIRCUIT_BREAKER.is_open("akshare:moneyflow"):
            try:
                import akshare as ak
                akshare_adapter = AKShareMoneyFlowAdapter(client=ak)
            except Exception:
                akshare_adapter = None
        sina_adapter = SinaMoneyFlowAdapter()
        return collect_money_flow(
            ts_code,
            tushare=tushare_adapter,
            akshare=akshare_adapter,
            extra_providers=(sina_adapter,),
            checked_at=checked_at,
            reference_as_of=reference_as_of,
        )

    def refresh_market_rankings(self) -> ActionOutcome:
        """Fetch a real A-share spot snapshot using the audited source fallback chain."""

        now = datetime.now()
        attempted_sources: list[str] = []
        invalid_response = False
        for source, fetcher in self._market_ranking_fetchers():
            attempted_sources.append(source)
            try:
                frame = fetcher()
                items = self._build_market_ranking_items(frame, source=source, as_of=now)
                items = self._with_market_ranking_industries(items, checked_at=now)
                self.repository.replace_market_rankings(items, refreshed_at=now, source=source)
            except (KeyError, TypeError, ValueError):
                invalid_response = True
                continue
            except Exception:
                continue
            return ActionOutcome(
                "market_rankings_refresh", "succeeded",
                details={"source": source, "item_count": len(items)},
            )
        error_code = "provider_invalid_response" if invalid_response else "provider_request_failed"
        self.repository.record_market_rankings_failure(
            error_code=error_code, checked_at=now, source=" → ".join(attempted_sources),
        )
        return ActionOutcome("market_rankings_refresh", "failed", error_code)

    def _market_ranking_fetchers(self) -> MarketSpotFetchers:
        if self._market_spot_fetchers is not None:
            return self._market_spot_fetchers
        if self._market_spot_fetcher is not None:
            return (("AKShare", self._market_spot_fetcher),)
        import akshare as ak

        return (
            ("AKShare·东方财富", ak.stock_zh_a_spot_em),
            ("AKShare·腾讯", ak.stock_zh_a_spot_tx),
            ("AKShare·新浪", ak.stock_zh_a_spot),
        )

    def _with_market_ranking_industries(
        self, items: list[MarketRankingItem], *, checked_at: datetime,
    ) -> list[MarketRankingItem]:
        """Attach one cached or provider-backed industry snapshot per unique stock."""

        snapshots = self._resolve_market_ranking_industries(
            tuple(sorted({item.ts_code for item in items})), checked_at=checked_at,
        )
        return [
            replace(
                item,
                industry_name=snapshots[item.ts_code][0],
                industry_source=(
                    snapshots[item.ts_code][1] if snapshots[item.ts_code][0] else None
                ),
                industry_checked_at=checked_at if snapshots[item.ts_code][0] else None,
            )
            for item in items
        ]

    def _resolve_market_ranking_industries(
        self, ts_codes: tuple[str, ...], *, checked_at: datetime,
    ) -> dict[str, tuple[str | None, str | None]]:
        snapshots: dict[str, tuple[str | None, str | None]] = {}
        missing: list[str] = []
        for ts_code in ts_codes:
            cached = self.repository.get_industry_profile(ts_code)
            if cached is not None and cached.source_verified:
                snapshots[ts_code] = (cached.industry_name, cached.source_id)
            else:
                missing.append(ts_code)
        if not missing:
            return snapshots
        if self._market_industries_fetcher is not None:
            snapshots.update(self._market_industries_fetcher(tuple(missing), checked_at))
            return {ts_code: snapshots.get(ts_code, (None, None)) for ts_code in ts_codes}

        providers: list[tuple[str, Any]] = []
        if self.settings.has_tushare_token:
            try:
                import tushare
                from finscope.services.tushare_market_facts import TushareMarketFactsProvider

                providers.append(("industries", TushareMarketFactsProvider(
                    client=tushare.pro_api(self.settings.tushare_token)
                )))
            except Exception:
                pass
        try:
            from finscope.services.baostock_market_facts import BaostockMarketFactsProvider

            providers.append(("industries", BaostockMarketFactsProvider()))
        except Exception:
            pass
        try:
            from finscope.services.akshare_market_facts import AKShareMarketFactsProvider

            providers.append(("profile", AKShareMarketFactsProvider()))
        except Exception:
            pass

        for method_name, provider in providers:
            try:
                if method_name == "industries":
                    facts_by_code = provider.fetch_industries(tuple(missing), checked_at=checked_at)
                    for ts_code in tuple(missing):
                        facts = facts_by_code.get(ts_code)
                        if facts is not None:
                            snapshots[ts_code] = self._persist_market_ranking_industry_facts(facts)
                    missing = [ts_code for ts_code in missing if snapshots.get(ts_code, (None, None))[0] is None]
                    if not missing:
                        break
                    continue
            except Exception:
                continue
            for ts_code in tuple(missing):
                try:
                    facts = provider.fetch_profile(ts_code, checked_at=checked_at)
                except Exception:
                    continue
                snapshots[ts_code] = self._persist_market_ranking_industry_facts(facts)
            missing = [ts_code for ts_code in missing if snapshots.get(ts_code, (None, None))[0] is None]
            if not missing:
                break
        return {ts_code: snapshots.get(ts_code, (None, None)) for ts_code in ts_codes}

    def _persist_market_ranking_industry_facts(self, facts: Any) -> tuple[str | None, str | None]:
        if facts.sources:
            self.repository.upsert_sources(facts.sources)
        for status in facts.statuses:
            if status.domain.value == "industry":
                self.repository.save_source_status(status)
        if facts.industry is None or not facts.industry.source_verified:
            return None, None
        self.repository.save_industry_profile(facts.industry)
        return facts.industry.industry_name, facts.industry.source_id

    @staticmethod
    def _build_market_ranking_items(
        frame: Any, *, source: str, as_of: datetime,
    ) -> list[MarketRankingItem]:
        required = (
            ("code", "name", "zxj", "zdf", "volume", "turnover")
            if source == "AKShare·腾讯"
            else ("代码", "名称", "最新价", "涨跌幅", "成交量", "成交额")
        )
        if not hasattr(frame, "columns") or not hasattr(frame, "to_dict") or any(column not in frame.columns for column in required):
            raise ValueError("market spot response is missing required columns")
        normalized: list[dict[str, object]] = []
        for row in frame.loc[:, list(required)].to_dict(orient="records"):
            raw_code = str(row["code"] if source == "AKShare·腾讯" else row["代码"])
            code = raw_code.removeprefix("sh").removeprefix("sz").removeprefix("bj").split(".", maxsplit=1)[0].zfill(6)
            if not code.isdigit() or len(code) != 6:
                raise ValueError("market spot code is invalid")
            fields = (("zxj", "zdf", "volume", "turnover") if source == "AKShare·腾讯" else ("最新价", "涨跌幅", "成交量", "成交额"))
            values = {key: float(row[key]) for key in fields}
            if not all(isfinite(value) for value in values.values()):
                raise ValueError("market spot numeric value is invalid")
            name = str(row["name"] if source == "AKShare·腾讯" else row["名称"]).strip()
            if not name:
                raise ValueError("market spot name is missing")
            suffix = "SH" if code.startswith("6") else "BJ" if code.startswith(("4", "8", "9")) else "SZ"
            normalized.append({
                "ts_code": f"{code}.{suffix}", "name": name,
                "latest_price": values[fields[0]], "change_percent": values[fields[1]],
                "volume": values[fields[2]], "amount": values[fields[3]],
            })
        if not normalized:
            raise ValueError("market spot response is empty")
        sorters = {
            "gainers": lambda item: (-float(item["change_percent"]), str(item["ts_code"])),
            "losers": lambda item: (float(item["change_percent"]), str(item["ts_code"])),
            "volume": lambda item: (-float(item["volume"]), str(item["ts_code"])),
            "amount": lambda item: (-float(item["amount"]), str(item["ts_code"])),
        }
        return [
            MarketRankingItem(
                ranking_type=ranking_type, rank=rank, ts_code=str(item["ts_code"]), name=str(item["name"]),
                latest_price=float(item["latest_price"]), change_percent=float(item["change_percent"]),
                volume=float(item["volume"]), amount=float(item["amount"]), as_of=as_of,
            )
            for ranking_type, sorter in sorters.items()
            for rank, item in enumerate(sorted(normalized, key=sorter)[:10], start=1)
        ]

    def _make_workflow(self) -> Any:
        if self._workflow_factory is not None:
            return self._workflow_factory()
        from finscope.graph.live import LLMRuntimeConfig, LiveResearchWorkflow
        from finscope.services.agent_strategies import AgentStrategyService
        from finscope.services.runtime_settings import (
            recommended_max_tokens,
            recommended_timeout_seconds,
        )

        effective_strategy = AgentStrategyService(
            self.repository, user_id=self.user_id, allow_custom=self._allow_custom,
        ).resolve_effective(
            fallback_pack_id=self.settings.agent_strategy_pack_id,
        )
        all_models = {self.settings.llm_model, *effective_strategy.role_model_overrides.values()}
        auto_max_tokens = max(
            recommended_max_tokens(
                model=model_name,
                thinking_mode=self.settings.llm_thinking_mode,
                debate_rounds=self.settings.llm_debate_rounds,
            )
            for model_name in all_models
        )
        auto_timeout = max(
            recommended_timeout_seconds(
                model=model_name,
                thinking_mode=self.settings.llm_thinking_mode,
                debate_rounds=self.settings.llm_debate_rounds,
            )
            for model_name in all_models
        )
        return LiveResearchWorkflow.from_openai(LLMRuntimeConfig(
            api_key=self.settings.llm_api_key or "",
            base_url=self.settings.llm_base_url,
            model=self.settings.llm_model,
            timeout_seconds=max(self.settings.llm_timeout_seconds, auto_timeout),
            max_tokens=auto_max_tokens,
            thinking_mode=self.settings.llm_thinking_mode,
            debate_rounds=self.settings.llm_debate_rounds,
            role_instructions=effective_strategy.role_instructions,
            role_model_overrides=effective_strategy.role_model_overrides,
            strategy_version=effective_strategy.version_tag,
        ))

    def _refresh_daily(self, ts_code: str, name: str) -> dict[str, Any]:
        """Reuse the Tushare-first/AKShare-fallback daily-bar sync service."""

        from finscope.data import AKShareProvider, FallbackMarketProvider, Security, TushareProvider
        from finscope.services.sync import SyncService

        end_date = date.today()
        # Keep about two years of real cached history.  This gives MA60 and
        # EMA144/EMA169 enough warm-up bars without fabricating their starts.
        # EMA288/EMA338 intentionally remain subject to the same evidence rule.
        start_date = end_date - timedelta(days=760)
        securities = (Security(ts_code=ts_code, name=name),)
        ak_provider = AKShareProvider(watchlist=securities, start_date=start_date, end_date=end_date)
        provider = (
            FallbackMarketProvider(
                TushareProvider(token=self.settings.tushare_token, watchlist=securities, start_date=start_date, end_date=end_date),
                ak_provider,
            )
            if self.settings.has_tushare_token
            else ak_provider
        )
        result = SyncService(provider, self.repository).sync(
            [ts_code], securities=securities, start_date=start_date, end_date=end_date,
        )
        return {
            "status": result.run.status,
            "error_code": result.run.error_code,
            "bars_written": result.bars_written,
        }

    def _refresh_financial(self, ts_code: str) -> dict[str, Any]:
        """Reuse fast Eastmoney datacenter F10 -> Tushare -> AKShare -> Baostock chain."""

        from finscope.services.akshare_financial import AKShareFinancialProvider
        from finscope.services.baostock_financial import BaostockFinancialProvider
        from finscope.services.eastmoney_datacenter_financial import (
            EastmoneyDatacenterFinancialProvider,
        )
        from finscope.services.financial_refresh import FinancialRefreshService

        dc_provider = EastmoneyDatacenterFinancialProvider()
        ak_provider = AKShareFinancialProvider()
        bs_provider = BaostockFinancialProvider()
        if self.settings.has_tushare_token:
            import tushare
            from finscope.services.tushare_financial import TushareFinancialProvider

            service = FinancialRefreshService(
                self.repository,
                dc_provider,
                TushareFinancialProvider(client=tushare.pro_api(self.settings.tushare_token)),
                extra_fallbacks=(ak_provider, bs_provider),
            )
        else:
            service = FinancialRefreshService(
                self.repository, dc_provider, ak_provider, extra_fallbacks=(bs_provider,),
            )
        result = service.refresh(ts_code)
        return {"cache_state": result.cache_state, "used_provider": result.used_provider}

    def _refresh_soft_risk_facts(self, ts_code: str) -> dict[str, int]:
        """Persist source-backed soft-risk coverage during an explicit refresh.

        This stores coverage evidence only; it must not create score deductions
        or infer a negative risk fact from an empty provider response.
        """

        import akshare
        import tushare

        from finscope.services.soft_risk_facts import SoftRiskFactsProvider

        client = tushare.pro_api(self.settings.tushare_token) if self.settings.has_tushare_token else None
        facts = SoftRiskFactsProvider(
            tushare_client=client, akshare_module=akshare,
        ).fetch(ts_code)
        if facts.sources:
            self.repository.upsert_sources(facts.sources)
        for status in facts.statuses:
            self.repository.save_source_status(status)
        return {"soft_risk_source_status_count": len(facts.statuses)}

    def _refresh_market_facts(
        self, ts_code: str, *, watchlist_name: str | None = None
    ) -> dict[str, Any]:
        """Reuse source-backed industry, valuation, event, and risk refresh logic."""

        from finscope.research import FactAvailability, FactDomain, SourceStatus
        from finscope.research.risk_checks import build_hard_risk_snapshot
        from finscope.services.akshare_market_facts import AKShareMarketFactsProvider

        provider = AKShareMarketFactsProvider()
        if isinstance(self.repository, SQLiteRepository):
            from concurrent.futures import ThreadPoolExecutor

            def _fetch_forecasts():
                if hasattr(provider, "fetch_performance_forecasts"):
                    return provider.fetch_performance_forecasts(ts_code)
                from finscope.services.akshare_market_facts import EventFacts

                return EventFacts(
                    (), (), SourceStatus(
                        ts_code=ts_code, domain=FactDomain.EVENT, provider="AKShare",
                        endpoint="stock_yjyg_em", availability=FactAvailability.NOT_COVERED,
                        checked_at=datetime.now(),
                    ),
                )

            fence = getattr(self, "_enrichment_fence", None)
            executor = (nullcontext() if fence else
                        ThreadPoolExecutor(max_workers=4, thread_name_prefix="finscope-mkt-facts"))
            with executor as pool:
                def submit(fn, *args):
                    if pool is not None:
                        return pool.submit(fn, *args)
                    if fence.closed or perf_counter() >= fence.deadline:
                        raise TimeoutError("Research enrichment expired")
                    return _submit_enrichment(fn, *args, nested=True)

                def fetch_events(fetch, *args):
                    # Do not wait for the profile, peer valuation or other feeds.
                    from finscope.services.event_impact_rules import classify_event_impacts

                    batch = fetch(*args)
                    self.repository.save_event_batch(
                        batch.sources, classify_event_impacts(batch.events), batch.status,
                    )
                    return batch

                f_profile = submit(provider.fetch_profile, ts_code)
                f_anns = submit(fetch_events, provider.fetch_announcements, ts_code)
                f_forecasts = submit(fetch_events, _fetch_forecasts)
                f_news = submit(fetch_events, provider.fetch_news, ts_code)
                profile = f_profile.result()
                announcements = f_anns.result()
                forecasts = f_forecasts.result()
                news = f_news.result()
        else:
            profile = provider.fetch_profile(ts_code)
            announcements = provider.fetch_announcements(ts_code)
            if hasattr(provider, "fetch_performance_forecasts"):
                forecasts = provider.fetch_performance_forecasts(ts_code)
            else:
                # Keep injected legacy adapters safely conservative: without the
                # dedicated forecast query this risk scope remains uncovered.
                from finscope.services.akshare_market_facts import EventFacts

                forecasts = EventFacts(
                    (),
                    (),
                    SourceStatus(
                        ts_code=ts_code,
                        domain=FactDomain.EVENT,
                        provider="AKShare",
                        endpoint="stock_yjyg_em",
                        availability=FactAvailability.NOT_COVERED,
                        checked_at=datetime.now(),
                    ),
                )
            news = provider.fetch_news(ts_code)
        fallback_provider = None
        fallback_profile = None
        fallback_announcements = None
        if self.settings.has_tushare_token:
            try:
                import tushare
                from finscope.services.tushare_market_facts import TushareMarketFactsProvider

                fallback_provider = TushareMarketFactsProvider(
                    client=tushare.pro_api(self.settings.tushare_token)
                )
            except Exception:
                fallback_provider = None
        if (
            profile.industry is None
            or profile.valuation is None
            or announcements.status.availability.value != "available"
        ) and fallback_provider is not None:
            if profile.industry is None or profile.valuation is None:
                fallback_profile = fallback_provider.fetch_profile(ts_code)
            if announcements.status.availability.value != "available":
                fallback_announcements = fallback_provider.fetch_announcements(ts_code)
                if isinstance(self.repository, SQLiteRepository):
                    self.repository.save_event_batch(
                        fallback_announcements.sources, fallback_announcements.events,
                        fallback_announcements.status,
                    )
        industry = profile.industry or (fallback_profile.industry if fallback_profile else None)
        valuation = profile.valuation or (fallback_profile.valuation if fallback_profile else None)
        tencent_profile = None
        if valuation is None:
            from finscope.services.tencent_market_facts import TencentMarketFactsProvider
            tencent_profile = TencentMarketFactsProvider().fetch_valuation(ts_code)
            valuation = tencent_profile.valuation
        events = [
            *announcements.events,
            *(fallback_announcements.events if fallback_announcements else ()),
            *forecasts.events,
            *news.events,
        ]
        # The classifier is deliberately local, deterministic, and invoked
        # only during the explicit provider-refresh workflow.  It upgrades a
        # narrow set of structured forecast facts; unmatched titles remain
        # unscored rather than becoming inferred sentiment.
        from finscope.services.event_impact_rules import classify_event_impacts

        events = list(classify_event_impacts(events))
        sources = [
            *profile.sources,
            *(fallback_profile.sources if fallback_profile else ()),
            *announcements.sources,
            *(fallback_announcements.sources if fallback_announcements else ()),
            *forecasts.sources,
            *news.sources,
            *(tencent_profile.sources if tencent_profile else ()),
        ]
        security_name = None
        security_name_status = None
        if fallback_provider is not None:
            try:
                security_name_facts = fallback_provider.fetch_security_name(ts_code)
            except Exception:
                security_name_facts = None
                security_name_status = SourceStatus(
                    ts_code=ts_code,
                    domain=FactDomain.HARD_RISK,
                    provider="Tushare",
                    endpoint="stock_basic_name",
                    availability=FactAvailability.UNAVAILABLE,
                    checked_at=datetime.now(),
                    error_code="request_failed",
                )
            if security_name_facts is not None:
                security_name = security_name_facts.security_name
                sources.extend(security_name_facts.sources)
                security_name_status = security_name_facts.status
        elif self.settings.has_tushare_token:
            # A configured-but-unreachable source must not turn into a false
            # "no ST risk" conclusion.  Persist the safe availability state.
            security_name_status = SourceStatus(
                ts_code=ts_code,
                domain=FactDomain.HARD_RISK,
                provider="Tushare",
                endpoint="stock_basic_name",
                availability=FactAvailability.UNAVAILABLE,
                checked_at=datetime.now(),
                error_code="request_failed",
            )
        if security_name is None:
            from finscope.services.tencent_market_facts import TencentMarketFactsProvider

            tencent_name_facts = TencentMarketFactsProvider().fetch_security_name(ts_code)
            security_name = tencent_name_facts.security_name
            sources.extend(tencent_name_facts.sources)
            security_name_status = tencent_name_facts.status
        event_batches = (announcements, forecasts, news, fallback_announcements)
        committed = isinstance(self.repository, SQLiteRepository)
        event_ids = {s.source_id for batch in event_batches if batch for s in batch.sources}
        remaining = [s for s in sources if not committed or s.source_id not in event_ids]
        if remaining:
            self.repository.upsert_sources(remaining)
        cninfo_links_updated = 0
        if watchlist_name:
            # CNINFO is an official-announcement lookup only.  It runs in the
            # explicit refresh path, accepts only a unique code/date/title
            # match, and never guesses links for ordinary news.
            from finscope.services.cninfo_links import unique_cninfo_url

            source_by_id = {source.source_id: source for source in sources}
            official_announcements = (
                *announcements.events,
                *(fallback_announcements.events if fallback_announcements else ()),
            )
            for event in official_announcements:
                if cninfo_links_updated >= 5:
                    break
                if event.kind not in {"official_announcement", "company_announcement"}:
                    continue
                source = source_by_id.get(event.source_id)
                if source is None or source.url is not None:
                    continue
                try:
                    url = unique_cninfo_url(
                        ts_code, watchlist_name, event.occurred_at, event.title
                    )
                except Exception:
                    # A link-enrichment outage must not invalidate the verified
                    # source facts that were already refreshed successfully.
                    continue
                if url and self.repository.update_source_url(event.source_id, url):
                    cninfo_links_updated += 1
        statuses = (
            *profile.statuses,
            *(fallback_profile.statuses if fallback_profile else ()),
            announcements.status,
            *((fallback_announcements.status,) if fallback_announcements else ()),
            forecasts.status,
            news.status,
            *(tencent_profile.statuses if tencent_profile else ()),
            *((security_name_status,) if security_name_status is not None else ()),
        )
        for status in statuses:
            if not committed or not any(batch and status is batch.status for batch in event_batches):
                self.repository.save_source_status(status)
        if industry is not None:
            self.repository.save_industry_profile(industry)
        written = len(events) if committed else self.repository.upsert_verified_events(events)
        self.repository.save_risk_snapshot(build_hard_risk_snapshot(
            ts_code=ts_code,
            as_of=datetime.now(),
            security_name=security_name,
            performance_forecasts=forecasts.events,
            performance_forecast_coverage_source_ids=tuple(
                source.source_id for source in forecasts.sources
            ),
            official_announcements=[
                *announcements.events,
                *(fallback_announcements.events if fallback_announcements else ()),
            ],
            official_announcement_coverage_source_ids=tuple(
                source.source_id
                for source in (
                    *announcements.sources,
                    *(fallback_announcements.sources if fallback_announcements else ()),
                )
            ),
        ))
        existing_valuation = self._cached_research_value("get_valuation_snapshot", ts_code)
        has_fresh_peer_valuation = (
            existing_valuation is not None
            and getattr(existing_valuation, "source_verified", False) is True
            and (
                getattr(existing_valuation, "industry_pe_percentile", None) is not None
                or getattr(existing_valuation, "industry_pb_percentile", None) is not None
            )
            and getattr(existing_valuation, "as_of", None) is not None
            and 0 <= (datetime.now().date() - existing_valuation.as_of.date()).days <= 5
        )
        if valuation is not None and not has_fresh_peer_valuation:
            self.repository.save_valuation_snapshot(valuation)
        valuation_enrichment_status = "available" if has_fresh_peer_valuation else None
        peer_industry_profiles = 0
        if not has_fresh_peer_valuation:
            if self.settings.has_tushare_token:
                import tushare
                valuation_client = tushare.pro_api(self.settings.tushare_token)
                peer_industry_profiles = self._refresh_peer_industry_universe(checked_at=datetime.now())
                self._prepare_tushare_peer_industries(
                    ts_code, client=valuation_client, checked_at=datetime.now(),
                )
                valuation_enrichment_status = self._enrich_tushare_valuation(
                    ts_code,
                    client=valuation_client,
                    as_of=self._peer_valuation_cutoff(ts_code, fallback=datetime.now()),
                ).availability.value
            else:
                peer_industry_profiles = self._refresh_peer_industry_universe(checked_at=datetime.now())
                from finscope.services.eastmoney_valuation_universe import EastmoneyValuationUniverseProvider
                valuation_enrichment_status = self._enrich_tushare_valuation(
                    ts_code,
                    client=EastmoneyValuationUniverseProvider(),
                    as_of=self._peer_valuation_cutoff(ts_code, fallback=datetime.now()),
                ).availability.value
        return {
            "events_written": written,
            "source_status_count": len(statuses),
            "valuation_enrichment": valuation_enrichment_status,
            "peer_industry_profiles": peer_industry_profiles,
            "cninfo_links_updated": cninfo_links_updated,
        }

    def _peer_valuation_cutoff(self, ts_code: str, *, fallback: datetime) -> datetime:
        """Use the newest cached daily bar as the peer valuation cutoff.

        This helper reads SQLite only.  It deliberately has no provider side
        effects, so an explicit refresh remains the sole external-data path.
        """

        try:
            bars = self.repository.get_daily_bars(ts_code)
        except (AttributeError, KeyError):
            return fallback
        return bars[-1].traded_at if bars else fallback

    def _enrich_tushare_valuation(self, ts_code: str, *, client: Any, as_of: datetime):
        """Persist only an auditable peer-percentile valuation result.

        This is intentionally invoked from the explicit manual refresh path.
        An empty or failed enrichment leaves any raw PE/PB snapshot untouched,
        so raw facts remain visible but cannot become an estimate score.
        """

        from finscope.research import FactAvailability, FactDomain, SourceStatus
        from finscope.services.tushare_valuation_enrichment import (
            TushareValuationEnrichmentService,
        )

        checked_at = datetime.now()
        try:
            result = TushareValuationEnrichmentService(
                self.repository, client=client
            ).enrich(ts_code, as_of=as_of, checked_at=checked_at)
            if result.status.availability in {FactAvailability.UNAVAILABLE, FactAvailability.EMPTY}:
                cached_result = self._enrich_valuation_from_cached_peers(
                    ts_code, as_of=as_of, checked_at=checked_at,
                )
                if cached_result is not None:
                    result = cached_result
            if (
                result.status.availability in {FactAvailability.UNAVAILABLE, FactAvailability.EMPTY}
                and getattr(client, "provider_name", None) != "Tencent"
            ):
                from finscope.services.tencent_valuation_universe import TencentValuationUniverseProvider

                known_codes = tuple(
                    self.repository.list_all_industry_profiles().keys()
                    if hasattr(self.repository, "list_all_industry_profiles")
                    else ()
                )
                if known_codes:
                    tx_result = TushareValuationEnrichmentService(
                        self.repository,
                        client=TencentValuationUniverseProvider(ts_codes=known_codes),
                    ).enrich(ts_code, as_of=as_of, checked_at=checked_at)
                    if tx_result.status.availability is FactAvailability.AVAILABLE:
                        result = tx_result
            if (
                result.status.availability in {FactAvailability.UNAVAILABLE, FactAvailability.EMPTY}
                and getattr(client, "provider_name", None) != "Eastmoney"
            ):
                from finscope.services.eastmoney_valuation_universe import EastmoneyValuationUniverseProvider
                result = TushareValuationEnrichmentService(
                    self.repository, client=EastmoneyValuationUniverseProvider()
                ).enrich(ts_code, as_of=as_of, checked_at=checked_at)
            if result.status.availability in {FactAvailability.UNAVAILABLE, FactAvailability.EMPTY}:
                from finscope.services.sina_valuation_universe import SinaValuationUniverseProvider
                result = TushareValuationEnrichmentService(
                    self.repository, client=SinaValuationUniverseProvider()
                ).enrich(ts_code, as_of=as_of, checked_at=checked_at)
        except Exception:
            result_status = SourceStatus(
                ts_code=ts_code,
                domain=FactDomain.VALUATION,
                provider="Tushare",
                endpoint="daily_basic_industry_percentile",
                availability=FactAvailability.UNAVAILABLE,
                checked_at=checked_at,
                error_code="enrichment_failed",
            )
            self.repository.save_source_status(result_status)
            return result_status
        if result.source is not None:
            self.repository.upsert_sources((result.source,))
        self.repository.save_source_status(result.status)
        if result.snapshot is not None:
            self.repository.save_valuation_snapshot(result.snapshot)
        return result.status

    def _enrich_valuation_from_cached_peers(
        self, ts_code: str, *, as_of: datetime, checked_at: datetime,
    ):
        """Compute auditable exact-industry peer percentiles from fresh SQLite valuation snapshots."""

        if not hasattr(self.repository, "list_all_valuation_snapshots") or not hasattr(self.repository, "list_all_industry_profiles"):
            return None
        from hashlib import sha256
        import json
        from finscope.models import SourceReference
        from finscope.research import FactAvailability, FactDomain, SourceStatus, ValuationSnapshot
        from finscope.services.tushare_valuation_enrichment import (
            MIN_EFFECTIVE_PEERS,
            PERCENTILE_FORMULA,
            ValuationEnrichmentResult,
            _percentile,
        )

        list_peer_profiles = getattr(self.repository, "list_verified_peer_industry_profiles", None)
        peer_profile_list = list_peer_profiles() if callable(list_peer_profiles) else []
        if peer_profile_list:
            profiles = {prof.ts_code: prof for prof in peer_profile_list}
        else:
            profiles = self.repository.list_all_industry_profiles()
        target_profile = profiles.get(ts_code)
        if target_profile is None or not target_profile.source_verified:
            return None
        all_vals = self.repository.list_all_valuation_snapshots()
        target_val = all_vals.get(ts_code)
        if target_val is None or not target_val.source_verified:
            return None
        target_pe = target_val.pe_ttm if (target_val.pe_ttm is not None and target_val.pe_ttm > 0) else None
        target_pb = target_val.pb if (target_val.pb is not None and target_val.pb > 0) else None
        if target_pe is None and target_pb is None:
            return None

        peer_pe: list[float] = []
        peer_pb: list[float] = []
        peer_method: str | None = None
        peer_as_of: datetime | None = None
        for peer_code, prof in profiles.items():
            if peer_code == ts_code or not prof.source_verified or prof.industry_name != target_profile.industry_name:
                continue
            val = all_vals.get(peer_code)
            if val is None or not val.source_verified:
                continue
            if not (0 <= (as_of.date() - val.as_of.date()).days <= 10):
                continue
            if val.pe_ttm is not None and val.pe_ttm > 0:
                peer_pe.append(float(val.pe_ttm))
            if val.pb is not None and val.pb > 0:
                peer_pb.append(float(val.pb))
            if peer_method is None and val.valuation_method in {
                "tushare_daily_basic_exact_industry",
                "eastmoney_clist_exact_industry",
                "sina_hq_node_exact_industry",
                "tencent_qt_exact_industry",
            }:
                peer_method = val.valuation_method
            if peer_as_of is None or val.as_of > peer_as_of:
                peer_as_of = val.as_of

        pe_pct = _percentile(target_pe, peer_pe) if target_pe is not None else None
        pb_pct = _percentile(target_pb, peer_pb) if target_pb is not None else None
        if pe_pct is None and pb_pct is None:
            return None

        resolved_method = peer_method or "tushare_daily_basic_exact_industry"
        resolved_as_of = peer_as_of or as_of
        evidence = {
            "schema": "finscope.valuation-peer-evidence.v1",
            "method": resolved_method,
            "method_version": "v1",
            "formula": PERCENTILE_FORMULA,
            "as_of": resolved_as_of.strftime("%Y-%m-%d"),
            "industry_name": target_profile.industry_name,
            "target_ts_code": ts_code,
            "pe_peer_count": len(peer_pe) if len(peer_pe) >= MIN_EFFECTIVE_PEERS else None,
            "pb_peer_count": len(peer_pb) if len(peer_pb) >= MIN_EFFECTIVE_PEERS else None,
        }
        excerpt = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        source_id = f"cached-peer-valuation-{ts_code}-{sha256(excerpt.encode()).hexdigest()[:12]}"
        source = SourceReference(
            source_id=source_id,
            source_type="financial",
            title=f"已验证全市场行业估值分位 {ts_code} ({resolved_as_of:%Y-%m-%d})",
            published_at=resolved_as_of,
            excerpt=excerpt,
        )
        all_source_ids = tuple(dict.fromkeys([*target_val.source_ids, source_id]))
        snapshot = ValuationSnapshot(
            ts_code=ts_code,
            as_of=resolved_as_of,
            source_ids=all_source_ids,
            pe_ttm=target_pe,
            pb=target_pb,
            pe_dynamic=target_val.pe_dynamic,
            pe_static=target_val.pe_static,
            pb_mrq=target_val.pb_mrq,
            ps_mrq=target_val.ps_mrq,
            ps_ttm=target_val.ps_ttm,
            industry_name=target_profile.industry_name,
            industry_pe_percentile=round(pe_pct, 4) if pe_pct is not None else None,
            industry_pb_percentile=round(pb_pct, 4) if pb_pct is not None else None,
            pe_peer_count=len(peer_pe) if pe_pct is not None else None,
            pb_peer_count=len(peer_pb) if pb_pct is not None else None,
            valuation_method=resolved_method,
            valuation_method_version="v1",
            peer_evidence_source_id=source_id,
            source_verified=True,
        )
        status = SourceStatus(
            ts_code=ts_code,
            domain=FactDomain.VALUATION,
            provider="CachedPeerUniverse",
            endpoint="cached_peer_industry_percentile",
            availability=FactAvailability.AVAILABLE,
            checked_at=checked_at,
            as_of=resolved_as_of,
            source_ids=(source_id,),
        )
        return ValuationEnrichmentResult(snapshot=snapshot, source=source, status=status)

    def _prepare_tushare_peer_industries(self, ts_code: str, *, client: Any, checked_at: datetime):
        """Persist the explicit, bounded industry universe needed by P2 only."""

        from finscope.research import FactAvailability, FactDomain, SourceStatus
        from finscope.services.tushare_peer_industries import (
            TusharePeerIndustryPreparationService,
        )

        try:
            result = TusharePeerIndustryPreparationService(client=client).prepare(
                ts_code, checked_at=checked_at,
            )
        except Exception:
            result_status = SourceStatus(
                ts_code=ts_code, domain=FactDomain.INDUSTRY, provider="Tushare",
                endpoint="stock_basic_peer_universe", availability=FactAvailability.UNAVAILABLE,
                checked_at=checked_at, error_code="preparation_failed",
            )
            self.repository.save_source_status(result_status)
            return result_status
        if result.source is not None:
            self.repository.upsert_sources((result.source,))
        for profile in result.profiles:
            save_profile = getattr(
                self.repository,
                "save_peer_industry_profile",
                self.repository.save_industry_profile,
            )
            save_profile(profile)
        self.repository.save_source_status(result.status)
        return result.status

    @staticmethod
    def _research_error_code(exc: Exception) -> str:
        from finscope.graph.errors import LLMOutputError, LLMRequestError, LLMUnavailableError

        if isinstance(exc, LLMUnavailableError):
            return "llm_unavailable"
        if isinstance(exc, LLMOutputError):
            return "llm_output_invalid"
        if isinstance(exc, LLMRequestError):
            return exc.error_code or "llm_request_failed"
        if isinstance(exc, ValueError):
            return "research_context_invalid"
        return "research_failed"


def generate_claimed_research(
    service: ActionService, repository: SQLiteRepository, job_id: str, ts_code: str,
    *, enrich_if_needed: bool,
) -> ActionOutcome:
    # Keep lightweight host adapters compatible without retrying an internal TypeError.
    if isinstance(service, ActionService):
        return service.generate_research(ts_code, job_id=job_id, enrich_if_needed=enrich_if_needed)

    from inspect import signature

    generate = service.generate_research
    try:
        signature(generate).bind(ts_code, enrich_if_needed=enrich_if_needed)
    except TypeError:
        outcome = generate(ts_code)
    else:
        outcome = generate(ts_code, enrich_if_needed=enrich_if_needed)
    if outcome.status == "succeeded":
        details = outcome.details or {}
        job = repository.update_research_job(
            job_id, status="succeeded", stage="completed", run_id=details.get("run_id"),
            notification_id=details.get("notification_id"), completed_at=datetime.now(),
        )
        if job.status != "succeeded":
            return ActionOutcome("research", "aborted", "research_job_inactive")
    return outcome
