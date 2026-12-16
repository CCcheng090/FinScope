"""Cached, deterministic watchlist scanner used by the manual task entrypoint."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import uuid

from finscope.research import IndustryKind, ResearchScorecard, ResearchStyle, ScorePolicy, build_scorecard
from finscope.storage import Notification, SQLiteRepository
from finscope.watchlist import WatchlistEntry


@dataclass(frozen=True, slots=True)
class ScanResult:
    scorecards: tuple[ResearchScorecard, ...]
    unavailable_symbols: tuple[str, ...]
    notifications_created: int


def scan_watchlist_from_cache(
    repository: SQLiteRepository,
    entries: list[WatchlistEntry],
    *,
    as_of: datetime | None = None,
    style: ResearchStyle = ResearchStyle.BALANCED,
    policy: ScorePolicy | None = None,
    strategy: object | None = None,
    notification_scope: str | None = None,
    notification_trading_date: str | None = None,
    emit_notifications: bool = True,
) -> ScanResult:
    """Score enabled entries from SQLite only; this function never fetches data.

    Unknown industry profiles and absent financial snapshots are deliberately
    passed to the score policy as missing coverage, not replaced with demo data.
    """

    now = as_of or datetime.now()
    previous = {item.ts_code: item for item in repository.list_latest_scorecards()}
    scorecards: list[ResearchScorecard] = []
    unavailable: list[str] = []
    notification_intents: list[tuple[str, str, str, str, str]] = []

    def notification_key(*, ts_code: str, category: str, meaningful_state: str) -> str | None:
        if notification_scope is None or notification_trading_date is None:
            return None
        return ":".join((
            "scan", notification_scope, style.value, notification_trading_date,
            ts_code, category, meaningful_state,
        ))
    for entry in entries:
        if not entry.enabled:
            continue
        try:
            bars = repository.get_daily_bars(entry.ts_code)
        except KeyError:
            unavailable.append(entry.ts_code)
            continue
        profile = repository.get_industry_profile(entry.ts_code)
        industry_kind = (
            profile.industry_kind if profile is not None and profile.source_verified
            else IndustryKind.UNKNOWN
        )
        financial = repository.get_financial_snapshot(entry.ts_code)
        valuation = repository.get_valuation_snapshot(entry.ts_code)
        if valuation is not None and not repository.has_resolvable_sources(valuation.source_ids):
            # A legacy/corrupt snapshot can remain readable in the workbench,
            # but cached deterministic scoring must never trust a source that
            # is no longer resolvable from SQLite.
            valuation = None
        events = repository.list_verified_events(entry.ts_code)
        risk_penalties = repository.list_verified_risk_penalties(entry.ts_code)
        risk_snapshot = repository.get_risk_snapshot(entry.ts_code)
        statuses = repository.list_source_statuses(entry.ts_code)
        additional_sources = [
            *(profile.source_id for _ in (0,) if profile is not None and profile.source_verified),
            *(financial.source_id for _ in (0,) if financial is not None),
            *(valuation.source_ids if valuation is not None else ()),
            *(item.source_id for item in events if item.verified),
            *(item.source_id for item in risk_penalties),
            *(risk_snapshot.source_ids if risk_snapshot is not None else ()),
        ]
        # A failed primary must remain auditable in the workbench, but it must
        # not make the whole domain look uncovered after a verified fallback
        # has persisted the same domain successfully.
        covered_domains = {
            item.domain
            for item in statuses
            if item.availability.value == "available"
        }
        status_gaps = [
            f"{item.domain.value}/{item.provider}/{item.endpoint}：{item.availability.value}"
            for item in statuses
            if item.domain not in covered_domains and item.availability.value != "available"
        ]
        uncovered_risks = [
            item.summary for item in (risk_snapshot.checks if risk_snapshot else ())
            if item.status.value in {"not_covered", "unavailable", "stale", "invalid"}
        ]
        if risk_snapshot is None:
            uncovered_risks = ["ST/退市风险未覆盖", "业绩预亏或大幅下修未覆盖", "重大负面公告未覆盖"]
        if not risk_penalties:
            uncovered_risks.append("可扣分软风险未覆盖")
        scorecard = build_scorecard(
            ts_code=entry.ts_code, as_of=now, industry_kind=industry_kind, bars=bars,
            financial_snapshot=financial,
            hard_risks=list(risk_snapshot.active_flags) if risk_snapshot else None,
            style=style, policy=policy,
            additional_source_ids=additional_sources,
            additional_data_gaps=status_gaps,
            uncovered_risks=uncovered_risks,
            valuation_snapshot=valuation,
            verified_events=events,
            verified_risk_penalties=risk_penalties,
            strategy=strategy,
        )
        scorecards.append(scorecard)
        if not emit_notifications:
            continue
        before = previous.get(entry.ts_code)
        if scorecard.hard_risk_triggered:
            notification_intents.append((
                entry.ts_code, "hard_risk", f"{entry.name}触发硬风险熔断",
                "本次评分已直接降为谨慎规避；请查看可验证来源。",
                "_".join(sorted(flag.code for flag in scorecard.hard_risk_flags)),
            ))
        elif scorecard.deep_research_eligible and (
            before is None or not before.deep_research_eligible
        ):
            notification_intents.append((
                entry.ts_code, "new_candidate", f"{entry.name}进入研究候选",
                f"关注分 {scorecard.score:g}，可由用户主动生成深度研究简报。", "eligible",
            ))
        elif before is not None and before.rating != scorecard.rating:
            notification_intents.append((
                entry.ts_code, "rating_change", f"{entry.name}关注评级变化",
                f"{before.rating.value} → {scorecard.rating.value}",
                f"{before.rating.value}_to_{scorecard.rating.value}",
            ))
    notifications = repository.save_scorecards_and_notifications(
        scorecards,
        [
            Notification(
                notification_id=uuid.uuid4().hex, ts_code=ts_code, category=category,
                title=title, body=body, created_at=now,
                dedupe_key=notification_key(
                    ts_code=ts_code, category=category, meaningful_state=meaningful_state,
                ),
            )
            for ts_code, category, title, body, meaningful_state in notification_intents
        ],
    )
    return ScanResult(tuple(scorecards), tuple(unavailable), notifications)
