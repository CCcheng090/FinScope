"""Adapters for explicitly requested refresh, scan, and LLM research actions.

This module is intentionally the only browser-facing write adapter.  It does
not change score policy or risk rules: it delegates to the already-audited
services and turns exceptions into stable, credential-safe outcome codes.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Any, Callable
from math import isfinite

from finscope.config import Settings
from finscope.storage import MarketRankingItem, SQLiteRepository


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


class ActionService:
    """Perform only actions explicitly selected by a user through POST."""

    def __init__(
        self,
        repository: SQLiteRepository,
        settings: Settings,
        *,
        workflow_factory: WorkflowFactory | None = None,
        market_spot_fetcher: MarketSpotFetcher | None = None,
        market_spot_fetchers: MarketSpotFetchers | None = None,
        market_industries_fetcher: MarketIndustriesFetcher | None = None,
        money_flow_collector: Callable[..., Any] | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings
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

    def refresh_stock(self, ts_code: str) -> ActionOutcome:
        """Synchronize one saved watchlist stock; this never calls an LLM."""

        try:
            entry = self.repository.get_watchlist_entry(ts_code)
        except KeyError:
            return ActionOutcome("refresh", "not_found", "watchlist_stock_not_found")
        if not self.settings.has_tushare_token:
            return ActionOutcome("refresh", "unavailable", "provider_not_configured")
        try:
            daily = self._refresh_daily(entry.ts_code, entry.name)
            financial = self._refresh_financial(entry.ts_code)
            market = self._refresh_market_facts(entry.ts_code, watchlist_name=entry.name)
            soft_risk = self._refresh_soft_risk_facts(entry.ts_code)
        except Exception:
            return ActionOutcome("refresh", "failed", "provider_request_failed")
        if daily["status"] != "succeeded":
            return ActionOutcome("refresh", "failed", str(daily.get("error_code") or "provider_request_failed"))
        try:
            self._recalculate_refreshed_scorecard(entry)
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

        scan_watchlist_from_cache(
            self.repository,
            [entry],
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

        try:
            self.repository.get_watchlist_entry(ts_code)
        except KeyError:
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

    def generate_research(self, ts_code: str) -> ActionOutcome:
        """Build a frozen scorecard context, then run and persist one LLM brief."""

        try:
            entry = self.repository.get_watchlist_entry(ts_code)
        except KeyError:
            return ActionOutcome("research", "not_found", "watchlist_stock_not_found")
        if not self.settings.can_use_llm:
            return ActionOutcome("research", "unavailable", "llm_not_configured")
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
            money_flow = self._collect_research_money_flow(
                ts_code, checked_at=checked_at,
                reference_as_of=max((bar.traded_at for bar in bars), default=None),
            )
            daily_source_ids = tuple(dict.fromkeys(bar.source_id for bar in bars))
            try:
                daily_sources = tuple(self.repository.get_sources(list(daily_source_ids)))
            except (AttributeError, KeyError, TypeError, ValueError):
                daily_sources = ()
            resolved_daily_ids = {source.source_id for source in daily_sources}
            technical_evidence = build_technical_research_evidence(
                ts_code, bars, money_flow=money_flow, daily_sources=daily_sources,
                unresolved_daily_source_ids=tuple(
                    source_id for source_id in daily_source_ids if source_id not in resolved_daily_ids
                ),
            )
            # These two packets are deliberately SQLite-only.  Generating a
            # brief may explicitly collect technical money-flow evidence, but
            # it must never refresh financial statements or silently fetch
            # announcements/news.  Missing repository capabilities in legacy
            # test adapters degrade to transparent "未覆盖" packets.
            financial = self._cached_research_value("get_financial_snapshot", ts_code)
            valuation = self._cached_research_value("get_valuation_snapshot", ts_code)
            industry = self._cached_research_value("get_industry_profile", ts_code)
            statuses = self._cached_research_list("list_source_statuses", ts_code)
            events = self._cached_research_list("list_verified_events", ts_code)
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
            context = build_scorecard_research_context(
                self.repository, scorecard, entry.name, technical_evidence=technical_evidence,
                fundamental_evidence=fundamental_evidence, news_evidence=news_evidence,
            )
            workflow = self._make_workflow()
            brief = workflow.invoke(context.event, context.sources, boundary=context.boundary())
            run_id = self.repository.save_scorecard_research_run(
                brief, context=context, model_name=self.settings.llm_model,
                prompt_version="tradingagents-lite-v2",
            )
            notification = self.repository.add_notification(
                ts_code=entry.ts_code,
                category="research",
                title="深度研究简报已成功生成",
                body=(
                    f"{entry.name}（{entry.ts_code}）的结构化研究简报已归档，"
                    "可在研究简报中查看。"
                ),
                dedupe_key=f"research-complete:{run_id}",
            )
        except Exception as exc:
            return ActionOutcome("research", "failed", self._research_error_code(exc))
        return ActionOutcome(
            "research", "succeeded",
            details={"run_id": run_id, "notification_id": notification.notification_id},
        )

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

        tushare_adapter = None
        if self.settings.has_tushare_token:
            try:
                import tushare
                tushare_adapter = TushareMoneyFlowAdapter(
                    client=tushare.pro_api(self.settings.tushare_token)
                )
            except Exception:
                tushare_adapter = None
        try:
            import akshare as ak
            akshare_adapter = AKShareMoneyFlowAdapter(client=ak)
        except Exception:
            akshare_adapter = None
        return collect_money_flow(
            ts_code, tushare=tushare_adapter, akshare=akshare_adapter, checked_at=checked_at,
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

        return LiveResearchWorkflow.from_openai(LLMRuntimeConfig(
            api_key=self.settings.llm_api_key or "",
            base_url=self.settings.llm_base_url,
            model=self.settings.llm_model,
            timeout_seconds=self.settings.llm_timeout_seconds,
            max_tokens=self.settings.llm_max_tokens,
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
        provider = FallbackMarketProvider(
            TushareProvider(token=self.settings.tushare_token, watchlist=securities, start_date=start_date, end_date=end_date),
            AKShareProvider(watchlist=securities, start_date=start_date, end_date=end_date),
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
        """Reuse the existing financial adapter without returning provider details."""

        from finscope.services.akshare_financial import AKShareFinancialProvider
        from finscope.services.financial_refresh import FinancialRefreshService
        from finscope.services.tushare_financial import TushareFinancialProvider

        import tushare

        result = FinancialRefreshService(
            self.repository,
            TushareFinancialProvider(client=tushare.pro_api(self.settings.tushare_token)),
            AKShareFinancialProvider(),
        ).refresh(ts_code)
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
        if sources:
            self.repository.upsert_sources(sources)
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
            self.repository.save_source_status(status)
        if industry is not None:
            self.repository.save_industry_profile(industry)
        if valuation is not None:
            self.repository.save_valuation_snapshot(valuation)
        valuation_enrichment_status = None
        peer_industry_profiles = 0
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
                # Peer statistics must be pinned to the last actual trading
                # session in the local daily-bar cache.  The raw valuation
                # provider's ``as_of`` can be a wall-clock refresh timestamp
                # (for example, a Sunday), which is not auditable as a market
                # data cutoff.
                as_of=self._peer_valuation_cutoff(ts_code, fallback=datetime.now()),
            ).availability.value
        written = self.repository.upsert_verified_events(events)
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
            return "llm_request_failed"
        if isinstance(exc, ValueError):
            return "research_context_invalid"
        return "research_failed"
