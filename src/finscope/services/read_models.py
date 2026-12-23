"""Pure read models for the browser API.

This module intentionally depends only on local repository contracts and
deterministic value objects.  It never imports a provider, refresh service, or
LLM workflow; all functions are projections over existing SQLite rows.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from statistics import fmean
from urllib.parse import urlsplit, urlunsplit

from finscope.api.schemas.overview import CandidateRiskTone
from finscope.graph.validation import enforce_debate_verdict_integrity, guarded_brief
from finscope.research.scoring import RATING_LABELS, ResearchScorecard
from finscope.services.risk_radar import build_risk_radar
from finscope.storage import (
    DEFAULT_LOCAL_USER_ID,
    ArchivedResearchRun,
    Notification,
    ScheduledScanRun,
    SQLiteRepository,
)


def _call_scoped(fn, *args, user_id: str = DEFAULT_LOCAL_USER_ID, **kwargs):
    """Pass ``user_id`` to repository methods for non-default tenants."""

    if user_id != DEFAULT_LOCAL_USER_ID:
        return fn(*args, user_id=user_id, **kwargs)
    return fn(*args, **kwargs)


WATCHLIST_CACHE_SCOPE_LABEL = "已启用自选股真实缓存"
CSI300_NOT_CONNECTED = "未接通"
QUALIFIED_NO_HARD_RISK = "未发现已验证熔断项，不代表全部风险已核查。"
SAFE_SOURCE_ERROR_CODES = frozenset({
    "permission_denied", "source_unavailable", "rate_limited", "stale_data", "invalid_data",
})


def _timestamp(value):
    return value.isoformat() if value is not None else None


def _scan_dto(run: ScheduledScanRun | None) -> dict[str, object] | None:
    if run is None:
        return None
    return {
        "run_id": run.run_id, "scope": run.scope, "style": run.style,
        "trading_date": run.trading_date, "status": run.status,
        "started_at": _timestamp(run.started_at), "completed_at": _timestamp(run.completed_at),
        "scanned_count": run.scanned_count, "candidate_count": run.candidate_count,
        "notification_count": run.notification_count, "attempt_count": run.attempt_count,
        "reason_code": run.error_code,
    }


def latest_scan(repository: SQLiteRepository) -> dict[str, object] | None:
    """Return only durable scan ledger data, never schedule or run a scan."""

    return _scan_dto(repository.latest_scheduled_scan_run())


def _latest_scorecards_by_code(repository: SQLiteRepository) -> dict[str, ResearchScorecard]:
    """Select one persisted latest scorecard per code without recalculation."""

    result: dict[str, ResearchScorecard] = {}
    for card in repository.list_latest_scorecards():
        result.setdefault(card.ts_code, card)
    return result


def _candidate_reason(card: ResearchScorecard) -> str:
    if card.hard_risk_triggered:
        return "已触发硬风险熔断"
    reasons: list[str] = []
    if card.coverage_rate < 0.8:
        reasons.append("数据覆盖率限制")
    reasons.extend(card.data_gaps[:1])
    return "；".join(reasons) if reasons else "评分卡数据完整"


def _candidate_risk_status(repository: SQLiteRepository, card: ResearchScorecard) -> dict[str, str | CandidateRiskTone]:
    """Project persisted hard-risk facts into a browser-ready qualified status.

    This is presentation mapping over persisted deterministic records, not a
    scoring or risk recalculation.  It deliberately keeps unverified states
    neutral rather than inferring a negative risk result from missing data.
    """

    if card.hard_risk_triggered:
        return {
            "label": "已触发硬风险熔断",
            "tone": CandidateRiskTone.RISK,
            "qualified_wording": "已保存评分卡记录了硬风险熔断；请查看核查来源与数据时间。",
        }
    snapshot = repository.get_risk_snapshot(card.ts_code)
    if snapshot is None:
        return {
            "label": "硬风险核查未覆盖",
            "tone": CandidateRiskTone.UNCOVERED,
            "qualified_wording": "尚无已保存的硬风险核查快照；数据缺失不代表无风险。",
        }
    states = {item.status.value for item in snapshot.checks}
    if "verified_present" in states:
        return {
            "label": "存在已验证熔断项",
            "tone": CandidateRiskTone.RISK,
            "qualified_wording": "已保存核查快照存在已验证风险；请查看来源与核查时间。",
        }
    if "verified_absent" in states:
        return {
            "label": "未发现已验证硬风险熔断",
            "tone": CandidateRiskTone.UNCOVERED,
            "qualified_wording": QUALIFIED_NO_HARD_RISK,
        }
    if "stale" in states:
        return {
            "label": "硬风险核查数据过期",
            "tone": CandidateRiskTone.WATCH,
            "qualified_wording": "已保存的硬风险核查存在过期项；不代表当前无风险。",
        }
    if "unavailable" in states:
        return {
            "label": "硬风险来源不可用",
            "tone": CandidateRiskTone.UNCOVERED,
            "qualified_wording": "已保存的风险来源不可用；数据缺失不代表无风险。",
        }
    return {
        "label": "硬风险核查未覆盖",
        "tone": CandidateRiskTone.UNCOVERED,
        "qualified_wording": "已保存的硬风险核查范围不完整；数据缺失不代表无风险。",
    }


def overview(
    repository: SQLiteRepository, *, user_id: str = DEFAULT_LOCAL_USER_ID,
) -> dict[str, object]:
    entries = {
        entry.ts_code: entry
        for entry in _call_scoped(
            repository.list_watchlist_entries, enabled_only=True, user_id=user_id,
        )
    }
    scorecards = _latest_scorecards_by_code(repository)
    def candidate_item(code: str, name: str, card: ResearchScorecard) -> dict[str, object]:
        return {
            "ts_code": code, "name": name, "rating": RATING_LABELS[card.rating],
            "score": card.score, "coverage_rate": card.coverage_rate,
            "hard_risk_triggered": card.hard_risk_triggered,
            "risk_penalty": card.risk_penalty, "reason": _candidate_reason(card),
            "risk_status": _candidate_risk_status(repository, card),
            "as_of": _timestamp(card.as_of), "data_gaps": list(card.data_gaps),
        }

    candidates = []
    for code, entry in entries.items():
        card = scorecards.get(code)
        if card is None:
            continue
        candidates.append(candidate_item(code, entry.name, card))
    candidates.sort(key=lambda item: (-float(item["score"]), str(item["ts_code"])))

    universe = repository.get_csi300_universe_status()
    members = repository.list_csi300_constituents()
    directory_complete = len(members) == 300 and universe.member_count == 300
    fresh_codes: set[str] = set()
    now = datetime.now()
    latest_dates = (
        repository.latest_daily_bar_dates()
        if hasattr(repository, "latest_daily_bar_dates")
        else {}
    )
    if latest_dates:
        for member in members:
            latest_at = latest_dates.get(member.ts_code)
            if latest_at is not None and 0 <= (now.date() - latest_at.date()).days <= 10:
                fresh_codes.add(member.ts_code)
    else:
        for member in members:
            try:
                bars = repository.get_daily_bars(member.ts_code)
            except KeyError:
                continue
            if bars and 0 <= (now.date() - max(item.traded_at for item in bars).date()).days <= 10:
                fresh_codes.add(member.ts_code)
    csi300_candidates = [
        candidate_item(member.ts_code, member.name, scorecards[member.ts_code])
        for member in members
        if (
            directory_complete
            and
            member.ts_code in fresh_codes
            and member.ts_code in scorecards
            and scorecards[member.ts_code].deep_research_eligible
        )
    ]
    csi300_candidates.sort(key=lambda item: (-float(item["score"]), str(item["ts_code"])))
    if universe.state == "data_missing" and not members:
        csi300_status = "未接通"
        csi300_error_code = universe.error_code
    elif not directory_complete:
        csi300_status = "来源不可用（目录不完整）"
        csi300_error_code = "invalid_data"
    elif universe.state == "unavailable":
        csi300_status = "来源不可用"
        csi300_error_code = universe.error_code
    else:
        csi300_status = f"已接入，缓存覆盖 {len(fresh_codes)}/{universe.member_count}"
        csi300_error_code = universe.error_code
    return {
        "scan_scope": WATCHLIST_CACHE_SCOPE_LABEL,
        "csi300_scan": {
            "status": csi300_status,
            "member_count": universe.member_count,
            "cached_count": len(fresh_codes),
            "checked_at": _timestamp(universe.checked_at),
            "as_of": _timestamp(universe.as_of),
            "error_code": csi300_error_code,
        },
        "latest_scheduled_scan": latest_scan(repository),
        "candidates": candidates,
        "csi300_candidates": csi300_candidates,
        "unread_notifications": {
            "count": len(
                _call_scoped(repository.list_notifications, unread_only=True, user_id=user_id)
            )
        },
    }


def search_stocks(
    repository: SQLiteRepository,
    *,
    query: str = "",
    enabled: bool | None = None,
    user_id: str = DEFAULT_LOCAL_USER_ID,
) -> list[dict[str, object]]:
    """Search only the local directory and watchlist, by code or display name."""

    entries = {
        entry.ts_code: entry
        for entry in _call_scoped(repository.list_watchlist_entries, user_id=user_id)
    }
    records = {item.ts_code: item for item in repository.list_security_directory()}
    records.update({item.ts_code: item for item in repository.list_securities()})
    needle = query.strip().lower()
    items: list[dict[str, object]] = []
    for code, security in records.items():
        entry = entries.get(code)
        is_enabled = entry.enabled if entry is not None else False
        if enabled is not None and is_enabled is not enabled:
            continue
        if needle and needle not in code.lower() and needle not in security.name.lower():
            continue
        items.append({"ts_code": code, "name": security.name, "enabled": is_enabled})
    return sorted(items, key=lambda item: str(item["ts_code"]))


def _moving_average(values: list[float], window: int, index: int) -> float | None:
    if index + 1 < window:
        return None
    return round(fmean(values[index + 1 - window:index + 1]), 4)


_DAILY_BAR_RANGE_DAYS = {"1m": 31, "3m": 92, "6m": 183, "1y": 366}


def daily_bar_series(repository: SQLiteRepository, ts_code: str, requested_range: str) -> dict[str, object]:
    """Return an OHLCV range from SQLite only, with averages over full cache history."""

    security = (
        repository.get_security(ts_code)
        if hasattr(repository, "get_security")
        else next((item for item in repository.list_securities() if item.ts_code == ts_code), None)
    )
    if security is None:
        raise KeyError(ts_code)
    try:
        bars = repository.get_daily_bars(ts_code)
    except KeyError:
        bars = []
    if not bars:
        return {
            "ts_code": ts_code, "requested_range": requested_range, "state": "数据缺失",
            "available_from": None, "available_to": None, "total_count": 0, "bars": [],
        }
    closes = [item.close for item in bars]
    latest_at = bars[-1].traded_at
    cutoff = None if requested_range == "all" else latest_at - timedelta(days=_DAILY_BAR_RANGE_DAYS[requested_range])
    rendered = [
        {
            "traded_at": _timestamp(item.traded_at), "open": item.open, "high": item.high,
            "low": item.low, "close": item.close, "volume": item.volume,
            "ma5": _moving_average(closes, 5, index), "ma20": _moving_average(closes, 20, index),
            "ma60": _moving_average(closes, 60, index), "source_id": item.source_id,
        }
        for index, item in enumerate(bars)
        if cutoff is None or item.traded_at >= cutoff
    ]
    return {
        "ts_code": ts_code, "requested_range": requested_range, "state": "available",
        "available_from": _timestamp(bars[0].traded_at), "available_to": _timestamp(latest_at),
        "total_count": len(bars), "bars": rendered,
    }


def _public_factor_details(card: ResearchScorecard) -> dict[str, dict[str, object]]:
    """Expose sanitized factor details (including compact TV vote counts) without bulky source_ids lists."""

    return {
        name: {
            key: value
            for key, value in details.items()
            if key != "source_ids"
        }
        for name, details in (card.factor_details or {}).items()
    }


def _workbench_scorecard(card: ResearchScorecard | None) -> dict[str, object] | None:
    if card is None:
        return None
    return {
        "score": card.score, "rating": RATING_LABELS[card.rating], "coverage_rate": card.coverage_rate,
        "style": card.style.value, "policy_version": card.policy_version,
        "base_score": card.base_score, "risk_penalty": card.risk_penalty,
        "hard_risk_triggered": card.hard_risk_triggered, "data_gaps": list(card.data_gaps),
        "risk_not_covered": list(card.risk_not_covered),
        "factor_scores": card.factor_scores, "factor_statuses": {
            name: status.value for name, status in card.factor_statuses.items()
        },
        "factor_details": _public_factor_details(card),
    }


def _model_dump(value):
    return value.model_dump(mode="json") if value is not None else None


def _snapshot_availability(value) -> dict[str, object]:
    """Make missing cached facts explicit instead of implying a negative fact."""

    payload = _model_dump(value)
    return {"state": "available" if payload is not None else "数据缺失", "data": payload}


def _source_dto(source) -> dict[str, object]:
    """Expose auditable source identity and a credential-free public URL."""
    return {
        "source_id": source.source_id, "source_type": source.source_type,
        "title": source.title, "published_at": _timestamp(source.published_at),
        "excerpt": source.excerpt, "url": _safe_source_url(source.url),
    }


def _safe_source_url(value) -> str | None:
    """Return only a public HTTP(S) link with credentials and tracking removed."""

    if value is None:
        return None
    try:
        parsed = urlsplit(str(value))
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return None
        netloc = parsed.hostname
        if parsed.port:
            netloc = f"{netloc}:{parsed.port}"
        return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))
    except ValueError:
        return None


def _safe_error_code(value: str | None) -> str | None:
    """Provider errors are untrusted persisted data, not public diagnostics."""

    return value if value in SAFE_SOURCE_ERROR_CODES else ("unknown_error" if value else None)


def _source_status_dto(status) -> dict[str, object]:
    return {
        "ts_code": status.ts_code, "domain": status.domain.value,
        "availability": status.availability.value,
        "checked_at": _timestamp(status.checked_at), "as_of": _timestamp(status.as_of),
        "source_ids": list(status.source_ids), "error_code": _safe_error_code(status.error_code),
    }


def _collection_availability(items: list[dict[str, object]], *, empty_state: str = "未覆盖") -> dict[str, object]:
    return {"state": "available" if items else empty_state, "items": items}


def _scorecard_availability(card: ResearchScorecard | None) -> dict[str, object]:
    if card is None:
        return {"state": "数据缺失", "data": None, "gaps": ["尚无持久化评分卡"]}
    return {"state": "available", "data": _workbench_scorecard(card), "gaps": list(card.data_gaps)}


_SOFT_RISK_COVERAGE = (
    ("pledge", "股权质押", "individual_pledge"),
    ("shareholder_change", "股东变动", "shareholder_change"),
    ("unlock", "限售解禁", "share_float"),
)


def _soft_risk_coverage(source_statuses) -> dict[str, object]:
    """Project persisted soft-risk query coverage without calling providers."""

    availability_rank = {"available": 3, "empty": 3, "stale": 2, "unavailable": 1}
    by_endpoint = {}
    for status in source_statuses:
        previous = by_endpoint.get(status.endpoint)
        if previous is None or (
            availability_rank.get(status.availability.value, 0), status.checked_at
        ) > (
            availability_rank.get(previous.availability.value, 0), previous.checked_at
        ):
            by_endpoint[status.endpoint] = status
    items: list[dict[str, object]] = []
    checked_count = 0
    unavailable_count = 0
    for key, name, endpoint in _SOFT_RISK_COVERAGE:
        status = by_endpoint.get(endpoint)
        if status is None:
            state, source_ids = "未覆盖", []
        elif status.availability.value in {"available", "empty"}:
            state, source_ids = "已核查", list(status.source_ids)
            checked_count += 1
        elif status.availability.value == "unavailable":
            state, source_ids = "来源不可用", []
            unavailable_count += 1
        else:
            state, source_ids = "未覆盖", []
        items.append({"key": key, "name": name, "state": state, "source_ids": source_ids})
    overall = (
        "已核查" if checked_count == len(_SOFT_RISK_COVERAGE)
        else "部分已核查" if checked_count
        else "来源不可用" if unavailable_count == len(_SOFT_RISK_COVERAGE)
        else "未覆盖"
    )
    return {"state": overall, "items": items}


def _risk_read_model(card: ResearchScorecard | None, risk_snapshot, penalties, source_statuses) -> dict[str, object]:
    """Do not describe unpersisted risk coverage as a verified absence."""

    penalty_items = [_model_dump(item) for item in penalties]
    gaps: list[str] = []
    qualified_status: str | None = None
    if risk_snapshot is None:
        state = "未覆盖"
        gaps.append("缺少已保存的硬风险核查快照")
    else:
        statuses = {item.status.value for item in risk_snapshot.checks}
        if card is not None and card.hard_risk_triggered:
            state = "已触发硬风险熔断"
        elif "verified_present" in statuses:
            state = "存在已验证熔断项"
        elif statuses and statuses == {"verified_absent"}:
            state = "已核查"
            qualified_status = QUALIFIED_NO_HARD_RISK
        elif "stale" in statuses:
            state = "数据过期"
        elif "unavailable" in statuses:
            state = "来源不可用"
        else:
            state = "未覆盖"
        if not risk_snapshot.checks:
            gaps.append("硬风险核查范围为空")
        gaps.extend(item.summary for item in risk_snapshot.checks if item.status.value in {"not_covered", "unavailable", "stale"})
    soft_risk_coverage = _soft_risk_coverage(source_statuses)
    if not penalty_items and soft_risk_coverage["state"] == "未覆盖":
        gaps.append("软风险项目尚未覆盖，当前未纳入质押、股东变动和限售解禁信息。")
    elif not penalty_items and soft_risk_coverage["state"] == "来源不可用":
        gaps.append("软风险来源当前不可用，当前未纳入质押、股东变动和限售解禁信息。")
    return {
        "state": state, "qualified_status": qualified_status,
        "snapshot": _snapshot_availability(risk_snapshot),
        "verified_penalties": _collection_availability(penalty_items),
        "soft_risk_coverage": soft_risk_coverage,
        "gaps": gaps,
    }


def _append_source_ids(target: list[str], values) -> None:
    """Add source identifiers in stable order without trusting representation shape."""

    for value in values:
        if isinstance(value, str) and value and value not in target:
            target.append(value)


def _workbench_source_ids(
    *, bars, card, risk_snapshot, penalties, financial, industry, valuation, events, source_statuses,
) -> list[str]:
    """Collect provenance for every local fact projected by the workbench."""

    ids: list[str] = []
    _append_source_ids(ids, (item.source_id for item in bars))
    if card is not None:
        _append_source_ids(ids, card.source_ids)
        _append_source_ids(ids, card.risk_penalty_source_ids)
        _append_source_ids(ids, (flag.source_id for flag in card.hard_risk_flags))
        for details in card.factor_details.values():
            source_values = details.get("source_ids", ())
            if isinstance(source_values, str):
                _append_source_ids(ids, (source_values,))
            elif isinstance(source_values, (tuple, list)):
                _append_source_ids(ids, source_values)
    if risk_snapshot is not None:
        _append_source_ids(ids, risk_snapshot.source_ids)
    _append_source_ids(ids, (item.source_id for item in penalties))
    if financial is not None:
        _append_source_ids(ids, (financial.source_id,))
    if industry is not None:
        _append_source_ids(ids, (industry.source_id,))
    if valuation is not None:
        _append_source_ids(ids, valuation.source_ids)
    _append_source_ids(ids, (item.source_id for item in events))
    for status in source_statuses:
        _append_source_ids(ids, status.source_ids)
    return ids


def _resolve_sources(repository: SQLiteRepository, source_ids: list[str]) -> tuple[list, list[str]]:
    """Resolve source rows in one batch query while preserving order and missing IDs."""

    if hasattr(repository, "get_sources_map"):
        resolved_map = repository.get_sources_map(source_ids)
        resolved = [resolved_map[sid] for sid in source_ids if sid in resolved_map]
        missing = [sid for sid in source_ids if sid not in resolved_map]
        return resolved, missing

    resolved = []
    missing: list[str] = []
    for source_id in source_ids:
        try:
            resolved.append(repository.get_sources([source_id])[0])
        except KeyError:
            missing.append(source_id)
    return resolved, missing


def workbench(
    repository: SQLiteRepository, ts_code: str, *, user_id: str = DEFAULT_LOCAL_USER_ID,
) -> dict[str, object]:
    """Assemble a workbench entirely from persisted cache rows using O(1) lookups."""

    if hasattr(repository, "get_security"):
        security = repository.get_security(ts_code)
    else:
        securities = {item.ts_code: item for item in repository.list_securities()}
        security = securities.get(ts_code)
    if security is None:
        raise KeyError(ts_code)
    try:
        wl_entry = _call_scoped(repository.get_watchlist_entry, ts_code, user_id=user_id)
        is_enabled = bool(wl_entry.enabled)
    except KeyError:
        is_enabled = False
    try:
        bars = repository.get_daily_bars(ts_code)
    except KeyError:
        bars = []
    closes = [item.close for item in bars]
    market_bars = [{
        "traded_at": _timestamp(item.traded_at), "open": item.open, "high": item.high,
        "low": item.low, "close": item.close, "volume": item.volume,
        "ma5": _moving_average(closes, 5, index), "ma20": _moving_average(closes, 20, index),
        "ma60": _moving_average(closes, 60, index), "source_id": item.source_id,
    } for index, item in enumerate(bars)]
    card = (
        repository.get_latest_scorecard(ts_code)
        if hasattr(repository, "get_latest_scorecard")
        else _latest_scorecards_by_code(repository).get(ts_code)
    )
    risk_snapshot = repository.get_risk_snapshot(ts_code)
    penalties = repository.list_verified_risk_penalties(ts_code)
    financial = repository.get_financial_snapshot(ts_code)
    industry = repository.get_industry_profile(ts_code)
    valuation = repository.get_valuation_snapshot(ts_code)
    events = repository.list_verified_events(ts_code)
    source_statuses = repository.list_source_statuses(ts_code)
    source_ids = _workbench_source_ids(
        bars=bars, card=card, risk_snapshot=risk_snapshot, penalties=penalties,
        financial=financial, industry=industry, valuation=valuation, events=events,
        source_statuses=source_statuses,
    )
    sources, missing_source_ids = _resolve_sources(repository, source_ids)
    risk = _risk_read_model(card, risk_snapshot, penalties, source_statuses)
    radar_points = build_risk_radar(
        bars=bars,
        financial=financial,
        risk_snapshot=risk_snapshot,
    )
    risk["radar"] = {
        "state": (
            "available" if all(point.state == "available" for point in radar_points)
            else "partial" if any(point.state == "available" for point in radar_points)
            else "not_covered"
        ),
        "items": [point.as_dict() for point in radar_points],
    }
    from finscope.research.a_share_rules import compute_bar_risk_and_position_metrics

    trading_metrics = compute_bar_risk_and_position_metrics(
        bars,
        ts_code=ts_code,
        security_name=security.name,
    )
    trading_profile: dict[str, object] = {
        "bar_count": trading_metrics.bar_count,
        "latest_close": trading_metrics.latest_close,
        "avg_amount_20d_yuan": trading_metrics.avg_amount_20d_yuan,
        "low_liquidity_2e": trading_metrics.low_liquidity_2e,
        "chg_5d_pct": trading_metrics.chg_5d_pct,
        "zone_window_bars": trading_metrics.zone_window_bars,
        "zone_120d": trading_metrics.zone_120d,
        "chase_high_warning": trading_metrics.chase_high_warning,
        "risk_window_bars": trading_metrics.risk_window_bars,
        "ann_vol_pct": trading_metrics.ann_vol_pct,
        "max_drawdown_pct": trading_metrics.max_drawdown_pct,
        "worst_5d_pct": trading_metrics.worst_5d_pct,
        "worst_20d_pct": trading_metrics.worst_20d_pct,
        "next_limit_up": trading_metrics.next_limit_up,
        "next_limit_down": trading_metrics.next_limit_down,
        "limit_ratio": trading_metrics.limit_ratio,
    }
    recent_briefs: list[dict[str, object]] = []
    if hasattr(repository, "list_scorecard_research_runs"):
        try:
            archived_runs = _call_scoped(
                repository.list_scorecard_research_runs,
                ts_code=ts_code,
                limit=5,
                user_id=user_id,
            )
        except Exception:
            archived_runs = ()
        for item in archived_runs:
            verdict, audit = enforce_debate_verdict_integrity(
                item.brief.assessments, item.brief.debate_verdict, sources=_snapshot_sources(item),
            )
            verdict_winner: str | None = None
            if verdict is not None:
                issues = list(getattr(verdict, "issues", ()) or ())
                if issues:
                    bull_wins = sum(1 for iss in issues if getattr(iss, "verdict", None) == "bull_stronger")
                    bear_wins = sum(1 for iss in issues if getattr(iss, "verdict", None) == "bear_stronger")
                    insuff = sum(1 for iss in issues if getattr(iss, "verdict", None) == "insufficient_evidence")
                    if insuff == len(issues):
                        verdict_winner = "insufficient_evidence"
                    elif bull_wins > bear_wins:
                        verdict_winner = "bull"
                    elif bear_wins > bull_wins:
                        verdict_winner = "bear"
                    else:
                        verdict_winner = "draw"
            if audit.debate_complete is False:
                verdict_winner = "insufficient_evidence"
            risk_level_obj = getattr(item.brief, "risk_level", None)
            risk_level_str = (
                risk_level_obj.value
                if hasattr(risk_level_obj, "value")
                else (str(risk_level_obj) if risk_level_obj is not None else None)
            )
            recent_briefs.append({
                "run_id": item.run_id,
                "model_name": item.model_name,
                "prompt_version": item.prompt_version,
                "created_at": _timestamp(item.created_at),
                "snapshot_state": item.snapshot_state,
                "risk_level": risk_level_str,
                "final_summary": audit.note or item.brief.final_summary,
                "debate_complete": audit.debate_complete,
                "debate_integrity_note": audit.note,
                "verdict_winner": verdict_winner,
                "verdict_conviction": None,
                "debate_rounds_completed": getattr(verdict, "rounds_completed", None) if verdict is not None else None,
            })

    return {
        "identity": {"ts_code": ts_code, "name": security.name, "enabled": is_enabled},
        "market": {"bars": market_bars, "latest_data_at": _timestamp(bars[-1].traded_at) if bars else None,
                   "state": "available" if bars else "数据缺失"},
        "scorecard": _scorecard_availability(card),
        "risk": risk,
        "financial": _snapshot_availability(financial),
        "industry": _snapshot_availability(industry),
        "valuation": _snapshot_availability(valuation),
        "verified_events": _collection_availability([
            _model_dump(item) for item in events
        ]),
        "source_statuses": _collection_availability([
            _source_status_dto(item) for item in source_statuses
        ]),
        "sources": _collection_availability([_source_dto(item) for item in sources]),
        "provenance": {
            "state": "partial" if missing_source_ids else "complete",
            "missing_source_ids": missing_source_ids,
        },
        "trading_profile": trading_profile,
        "recent_briefs": recent_briefs,
    }


def notification_dto(item: Notification) -> dict[str, object]:
    return {
        "notification_id": item.notification_id, "ts_code": item.ts_code, "category": item.category,
        "title": item.title, "body": item.body, "created_at": _timestamp(item.created_at),
        "read_at": _timestamp(item.read_at),
    }


def archived_run_summary(run: ArchivedResearchRun) -> dict[str, object]:
    return {
        "run_id": run.run_id, "ts_code": run.ts_code, "name": run.brief.event.name, "model_name": run.model_name,
        "prompt_version": run.prompt_version, "created_at": _timestamp(run.created_at),
        "snapshot_state": run.snapshot_state,
    }


def _safe_claim_evidence(claim) -> dict[str, object]:
    payload: dict[str, object] = {
        "claim_id": claim.claim_id,
        "claim": claim.claim,
        "evidence_ids": list(claim.evidence_ids),
        "upstream_claim_ids": list(claim.upstream_claim_ids),
    }
    if getattr(claim, "debate_round", None) is not None:
        payload["debate_round"] = claim.debate_round
    if getattr(claim, "relation", None) is not None:
        payload["relation"] = claim.relation
    if getattr(claim, "target_claim_ids", None):
        payload["target_claim_ids"] = list(claim.target_claim_ids)
    if getattr(claim, "invalidation_condition", None):
        payload["invalidation_condition"] = claim.invalidation_condition
    return payload


def _safe_assessments(assessments: Iterable) -> list[dict[str, object]]:
    items: list[dict[str, object]] = []
    for item in assessments:
        entry: dict[str, object] = {
            "agent_name": item.agent_name,
            "stance": item.stance,
            "summary": item.summary,
            "claims": list(item.claims),
            "claim_evidence": [_safe_claim_evidence(claim) for claim in item.claim_evidence],
            "evidence_ids": list(item.evidence_ids),
            "uncertainties": list(item.uncertainties),
            "confidence": item.confidence,
        }
        if item.outcome:
            entry["outcome"] = item.outcome
        if item.validation_code:
            entry["validation_code"] = item.validation_code
        if getattr(item, "debate_round", None) is not None:
            entry["debate_round"] = item.debate_round
        if getattr(item, "debate_stage", None) is not None:
            entry["debate_stage"] = item.debate_stage
        if getattr(item, "strategy_version", None) is not None:
            entry["strategy_version"] = item.strategy_version
        items.append(entry)
    return items


def _snapshot_sources(run: ArchivedResearchRun):
    if run.snapshot is None:
        return None
    return {source.source_id: source for source in run.snapshot.sources}


def archived_run_detail(run: ArchivedResearchRun) -> dict[str, object]:
    """Render only archived data; never query mutable sources to fill history."""

    brief = guarded_brief(run.brief, sources=_snapshot_sources(run))
    snapshot = run.snapshot
    snapshot_dto = None if snapshot is None else {
        "version": snapshot.version, "scorecard_id": snapshot.scorecard_id,
        "scorecard": snapshot.scorecard.model_dump(mode="json"),
        "sources": {item.source_id: _source_dto(item) for item in snapshot.sources},
        "resolved_source_ids": list(snapshot.resolved_source_ids),
        "unresolved_source_ids": list(snapshot.unresolved_source_ids), "data_gaps": list(snapshot.data_gaps),
    }
    exec_brief = brief.executive_brief
    verdict = getattr(brief, "debate_verdict", None)
    return {
        **archived_run_summary(run), "scorecard_id": run.scorecard_id,
        "brief": {
            "brief_id": brief.brief_id, "event": brief.event.model_dump(mode="json"),
            "assessments": _safe_assessments(brief.assessments), "final_summary": brief.final_summary,
            "risk_level": brief.risk_level.value, "evidence_completeness": brief.evidence_completeness,
            "action": brief.action, "generated_at": _timestamp(brief.generated_at), "disclaimer": brief.disclaimer,
            "executive_brief": exec_brief.model_dump(mode="json") if exec_brief is not None else None,
            "debate_verdict": verdict.model_dump(mode="json") if verdict is not None else None,
        }, "snapshot": snapshot_dto,
    }


def _screener_item_dto(row) -> dict[str, object]:
    return {
        "ts_code": row.ts_code,
        "name": row.name,
        "industry_name": row.industry_name,
        "latest_price": row.latest_price,
        "change_percent": row.change_percent,
        "turnover_rate": row.turnover_rate,
        "volume": row.volume,
        "amount": row.amount,
        "pe_ttm": row.pe_ttm,
        "pb": row.pb,
        "hot_rank": row.hot_rank,
        "is_csi300": row.is_csi300,
        "in_watchlist": row.in_watchlist,
        "score": row.score,
        "rating": row.rating,
        "coverage_rate": row.coverage_rate,
        "hard_risk_triggered": row.hard_risk_triggered,
        "risk_penalty": row.risk_penalty,
        "risk_status": {
            "label": row.risk_label,
            "tone": row.risk_tone,
            "qualified_wording": row.risk_qualified_wording,
        },
        "reason": row.reason,
        "data_gaps": list(row.data_gaps),
        "as_of": _timestamp(row.as_of),
        "technical_score": row.technical_score,
        "fundamental_score": row.fundamental_score,
        "valuation_score": row.valuation_score,
        "technical_rating": row.technical_rating,
    }


def _fallback_screener_rows(
    repository: SQLiteRepository, *, user_id: str = DEFAULT_LOCAL_USER_ID,
) -> list[dict[str, object]]:
    """Pure read-only projection when stock_screener_snapshot has not been populated yet."""

    securities: dict[str, object] = {
        item.ts_code: item for item in repository.list_security_directory()
    }
    for item in repository.list_securities():
        securities[item.ts_code] = item
    if not securities:
        return []
    watchlist_codes = {
        entry.ts_code
        for entry in _call_scoped(
            repository.list_watchlist_entries, enabled_only=True, user_id=user_id,
        )
    }
    csi300_codes = {member.ts_code for member in repository.list_csi300_constituents()}
    scorecards = _latest_scorecards_by_code(repository)
    industries = repository.list_all_industry_profiles()
    valuations = repository.list_all_valuation_snapshots()
    latest_dates = repository.latest_daily_bar_dates()

    items: list[dict[str, object]] = []
    for code, sec in securities.items():
        card = scorecards.get(code)
        ind = industries.get(code)
        val = valuations.get(code)
        if card is not None:
            risk_status = _candidate_risk_status(repository, card)
            reason = _candidate_reason(card)
            score = card.score
            rating = RATING_LABELS[card.rating]
            coverage = card.coverage_rate
            hard_risk = card.hard_risk_triggered
            penalty = card.risk_penalty
            gaps = list(card.data_gaps)
            as_of = _timestamp(card.as_of)
        else:
            risk_status = {
                "label": "硬风险核查未覆盖",
                "tone": CandidateRiskTone.UNCOVERED,
                "qualified_wording": "尚无已保存的硬风险核查快照；数据缺失不代表无风险。",
            }
            reason = "尚无持久化评分卡"
            score = None
            rating = None
            coverage = None
            hard_risk = False
            penalty = 0.0
            gaps = []
            as_of = _timestamp(latest_dates.get(code))
        items.append({
            "ts_code": code,
            "name": sec.name,
            "industry_name": ind.industry_name if ind else (val.industry_name if val else None),
            "latest_price": None,
            "change_percent": None,
            "turnover_rate": None,
            "volume": None,
            "amount": None,
            "pe_ttm": val.pe_ttm if val else None,
            "pb": val.pb if val else None,
            "hot_rank": None,
            "is_csi300": code in csi300_codes,
            "in_watchlist": code in watchlist_codes,
            "score": score,
            "rating": rating,
            "coverage_rate": coverage,
            "hard_risk_triggered": hard_risk,
            "risk_penalty": penalty,
            "risk_status": {
                "label": risk_status["label"],
                "tone": risk_status["tone"].value if hasattr(risk_status["tone"], "value") else str(risk_status["tone"]),
                "qualified_wording": risk_status["qualified_wording"],
            },
            "reason": reason,
            "data_gaps": gaps,
            "as_of": as_of,
            "technical_score": card.factor_scores.get("technical") if card is not None else None,
            "fundamental_score": card.factor_scores.get("fundamental") if card is not None else None,
            "valuation_score": card.factor_scores.get("valuation") if card is not None else None,
            "technical_rating": (
                str(card.factor_details.get("technical", {}).get("tv_rating"))
                if card is not None and card.factor_details.get("technical", {}).get("tv_rating") is not None
                else None
            ),
        })
    return items


def screener_page(
    repository: SQLiteRepository,
    *,
    scope: str = "all",
    query: str = "",
    industry: str | None = None,
    rating: str | None = None,
    min_score: float | None = None,
    exclude_hard_risk: bool = False,
    sort: str = "score_desc",
    style: str = "balanced",
    page: int = 1,
    page_size: int = 50,
    user_id: str = DEFAULT_LOCAL_USER_ID,
) -> dict[str, object]:
    """Read paginated full-market screener rows from SQLite without side effects."""

    style_key = style if style in {"balanced", "momentum", "value"} else "balanced"
    result = _call_scoped(
        repository.query_screener,
        scope=scope,
        query=query,
        industry=industry,
        rating=rating,
        min_score=min_score,
        exclude_hard_risk=exclude_hard_risk,
        sort=sort,
        style=style_key,
        page=page,
        page_size=page_size,
        user_id=user_id,
    )
    if result.summary["total_count"] > 0:
        return {
            "items": [_screener_item_dto(row) for row in result.items],
            "total": result.total,
            "page": result.page,
            "page_size": result.page_size,
            "style": style_key,
            "industries": list(result.industries),
            "summary": dict(result.summary),
        }

    # Read-only fallback for legacy/seeded databases before first warmup
    all_rows = _fallback_screener_rows(repository, user_id=user_id)
    industries_set = sorted({str(r["industry_name"]) for r in all_rows if r["industry_name"]})
    bullish_labels = {"强烈看多", "看多", "强烈关注", "适度关注"}
    strong_labels = {"强烈看多", "强烈关注"}
    summary = {
        "total_count": len(all_rows),
        "scored_count": sum(1 for r in all_rows if r["score"] is not None),
        "eligible_count": sum(
            1 for r in all_rows
            if not r["hard_risk_triggered"] and (r["score"] or 0) >= 55 and r["rating"] in bullish_labels
        ),
        "strong_count": sum(1 for r in all_rows if r["rating"] in strong_labels),
        "hard_risk_count": sum(1 for r in all_rows if r["hard_risk_triggered"]),
        "watchlist_count": sum(1 for r in all_rows if r["in_watchlist"]),
        "csi300_count": sum(1 for r in all_rows if r["is_csi300"]),
        "latest_as_of": max((str(r["as_of"]) for r in all_rows if r["as_of"]), default=None),
    }
    filtered = all_rows
    if scope == "watchlist":
        filtered = [r for r in filtered if r["in_watchlist"]]
    elif scope == "csi300":
        filtered = [r for r in filtered if r["is_csi300"]]
    elif scope == "high_score":
        filtered = [
            r for r in filtered
            if not r["hard_risk_triggered"] and (r["score"] or 0) >= 55 and r["rating"] in bullish_labels
        ]
    elif scope == "risk":
        filtered = [r for r in filtered if r["hard_risk_triggered"]]
    elif scope == "hot":
        filtered = [r for r in filtered if r["hot_rank"] is not None]

    needle = query.strip().lower()
    if needle:
        filtered = [
            r for r in filtered
            if needle in str(r["ts_code"]).lower()
            or needle in str(r["name"]).lower()
            or needle in str(r["industry_name"] or "").lower()
        ]
    if industry:
        filtered = [r for r in filtered if r["industry_name"] == industry.strip()]
    if rating:
        filtered = [r for r in filtered if r["rating"] == rating.strip()]
    if min_score is not None:
        filtered = [r for r in filtered if r["score"] is not None and float(r["score"]) >= min_score]
    if exclude_hard_risk:
        filtered = [r for r in filtered if not r["hard_risk_triggered"]]

    filtered.sort(
        key=lambda r: (
            0 if r["score"] is not None else 1,
            -(float(r["score"]) if r["score"] is not None else -1.0),
            str(r["ts_code"]),
        )
    )
    safe_page = max(1, int(page))
    safe_size = min(200, max(1, int(page_size)))
    start = (safe_page - 1) * safe_size
    return {
        "items": filtered[start:start + safe_size],
        "total": len(filtered),
        "page": safe_page,
        "page_size": safe_size,
        "style": style_key,
        "industries": industries_set,
        "summary": summary,
    }


def hot_stocks_view(repository: SQLiteRepository, *, limit: int = 20) -> dict[str, object]:
    """Read cached popular/active stocks strictly from SQLite."""

    raw = repository.list_hot_stocks(limit=limit)
    items: dict[str, list[dict[str, object]]] = {}
    for category in ("popularity", "amount", "gainers", "high_score"):
        items[category] = [
            {
                "category": item.category,
                "rank": item.rank,
                "ts_code": item.ts_code,
                "name": item.name,
                "industry_name": item.industry_name,
                "latest_price": item.latest_price,
                "change_percent": item.change_percent,
                "amount": item.amount,
                "score": item.score,
                "rating": item.rating,
                "hard_risk_triggered": item.hard_risk_triggered,
                "risk_label": item.risk_label,
                "risk_tone": item.risk_tone,
                "as_of": _timestamp(item.as_of),
            }
            for item in raw.get(category, [])
        ]
    return {"items": items}


def research_job_dto(job) -> dict[str, object]:
    return {
        "job_id": job.job_id,
        "ts_code": job.ts_code,
        "name": job.name,
        "status": job.status,
        "stage": job.stage,
        "run_id": job.run_id,
        "notification_id": job.notification_id,
        "error_code": job.error_code,
        "created_at": _timestamp(job.created_at),
        "started_at": _timestamp(job.started_at),
        "completed_at": _timestamp(job.completed_at),
        "updated_at": _timestamp(job.updated_at),
    }
