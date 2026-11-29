"""Explicit, user-triggered operation endpoints."""

from __future__ import annotations

from datetime import date
from threading import Thread

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from finscope.api.deps import get_repository, get_settings
from finscope.api.routers.stocks import _canonical_ts_code
from finscope.api.schemas.actions import ActionOutcomeDTO
from finscope.api.schemas.common import ApiEnvelope
from finscope.api.schemas.market_rankings import MarketRankingsDTO
from finscope.config import Settings
from finscope.services.actions import ActionService
from finscope.services.csi300_cache_refresh import Csi300CacheRefreshService
from finscope.storage import Csi300CacheRefreshLeaseActiveError, SQLiteRepository


router = APIRouter(tags=["actions"])


def _actions(request: Request, repository: SQLiteRepository, settings: Settings) -> ActionService:
    """Allow tests/hosts to inject a safe adapter without provider creation at GET time."""

    supplied = getattr(request.app.state, "action_service", None)
    return supplied if supplied is not None else ActionService(repository, settings)


def _outcome_or_not_found(outcome) -> ApiEnvelope[ActionOutcomeDTO]:
    if outcome.status == "not_found":
        raise HTTPException(status_code=404)
    return ApiEnvelope[ActionOutcomeDTO](data=outcome.as_dict())


def _csi300_refresh_service(
    request: Request, repository: SQLiteRepository, settings: Settings,
) -> Csi300CacheRefreshService:
    """Build the explicit refresh dispatcher only for a CSI 300 POST."""

    supplied = getattr(request.app.state, "csi300_refresh_service", None)
    if supplied is not None:
        return supplied
    return Csi300CacheRefreshService(
        repository,
        refresh_one=_actions(request, repository, settings).refresh_csi300_constituent,
        worker_count=2,
    )


def _refresh_run_details(run) -> dict[str, object]:
    return {
        "run_id": run.run_id,
        "status": run.status,
        "total_count": run.total_count,
        "succeeded_count": run.succeeded_count,
        "partial_count": run.partial_count,
        "failed_count": run.failed_count,
        "skipped_count": run.skipped_count,
        "created_at": run.created_at.isoformat(),
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "error_code": run.error_code,
    }


def _dispatch_csi300_run(service: Csi300CacheRefreshService, run_id: str) -> None:
    """Start an actual daemon thread after the durable run record is returned."""

    Thread(
        target=service.run,
        args=(run_id,),
        daemon=True,
        name=f"finscope-csi300-{run_id[:18]}",
    ).start()


@router.post("/scans/cache", response_model=ApiEnvelope[ActionOutcomeDTO])
def run_cache_scan(
    request: Request,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    return _outcome_or_not_found(_actions(request, repository, settings).run_cache_scan())


@router.post("/scans/cache/recompute", response_model=ApiEnvelope[ActionOutcomeDTO])
def recompute_cache_scores(
    request: Request,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    return _outcome_or_not_found(_actions(request, repository, settings).recompute_cache_scores())


@router.post("/scans/csi300/refresh", response_model=ApiEnvelope[ActionOutcomeDTO])
def start_csi300_refresh(
    request: Request,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    """Explicitly create and dispatch one durable, two-worker CSI 300 refresh."""

    from finscope.services.actions import ActionOutcome

    if not settings.has_tushare_token:
        return _outcome_or_not_found(ActionOutcome(
            "csi300_cache_refresh", "unavailable", "provider_not_configured",
        ))
    service = _csi300_refresh_service(request, repository, settings)
    try:
        run = service.create_run()
    except ValueError:
        return _outcome_or_not_found(ActionOutcome(
            "csi300_cache_refresh", "unavailable", "csi300_directory_unavailable",
        ))
    _dispatch_csi300_run(service, run.run_id)
    return _outcome_or_not_found(ActionOutcome(
        "csi300_cache_refresh", "queued", details=_refresh_run_details(run),
    ))


@router.post("/scans/csi300/refresh/{run_id}/resume", response_model=ApiEnvelope[ActionOutcomeDTO])
def resume_csi300_refresh(
    run_id: str,
    request: Request,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    """Explicitly resume a stopped/interrupted run and return without waiting."""

    from finscope.services.actions import ActionOutcome

    if not settings.has_tushare_token:
        return _outcome_or_not_found(ActionOutcome(
            "csi300_cache_refresh_resume", "unavailable", "provider_not_configured",
        ))
    service = _csi300_refresh_service(request, repository, settings)
    try:
        run = service.resume_run(run_id)
    except KeyError:
        return _outcome_or_not_found(ActionOutcome(
            "csi300_cache_refresh_resume", "not_found", "refresh_run_not_found",
        ))
    except Csi300CacheRefreshLeaseActiveError:
        return _outcome_or_not_found(ActionOutcome(
            "csi300_cache_refresh_resume", "failed", "refresh_run_lease_active",
        ))
    except ValueError:
        return _outcome_or_not_found(ActionOutcome(
            "csi300_cache_refresh_resume", "failed", "refresh_run_not_resumable",
        ))
    _dispatch_csi300_run(service, run.run_id)
    return _outcome_or_not_found(ActionOutcome(
        "csi300_cache_refresh_resume", "queued", details=_refresh_run_details(run),
    ))


@router.post("/scans/csi300/refresh/{run_id}/stop", response_model=ApiEnvelope[ActionOutcomeDTO])
def stop_csi300_refresh(
    run_id: str,
    request: Request,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    """Request a durable stop without cancelling an in-flight provider call."""

    from finscope.services.actions import ActionOutcome

    try:
        run = _csi300_refresh_service(request, repository, settings).request_stop(run_id)
    except KeyError:
        return _outcome_or_not_found(ActionOutcome(
            "csi300_cache_refresh_stop", "not_found", "refresh_run_not_found",
        ))
    return _outcome_or_not_found(ActionOutcome(
        "csi300_cache_refresh_stop", "stopped", details=_refresh_run_details(run),
    ))


@router.get("/market-rankings", response_model=ApiEnvelope[MarketRankingsDTO])
def get_market_rankings(
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[MarketRankingsDTO]:
    """Read the retained local ranking cache; never calls AKShare or an LLM."""

    cached = repository.get_market_rankings()
    labels = {"data_missing": "数据缺失", "available": "可用", "unavailable": "来源不可用"}
    return ApiEnvelope[MarketRankingsDTO](data={
        "state": labels[cached.state], "source": cached.source,
        "checked_at": cached.checked_at, "error_code": cached.error_code,
        "items": {
            ranking_type: [
                {
                    "rank": item.rank, "ts_code": item.ts_code, "name": item.name,
                    "latest_price": item.latest_price, "change_percent": item.change_percent,
                    "volume": item.volume, "amount": item.amount, "as_of": item.as_of,
                    "industry_name": item.industry_name, "industry_source": item.industry_source,
                    "industry_checked_at": item.industry_checked_at,
                }
                for item in cached.items[ranking_type]
            ]
            for ranking_type in ("gainers", "losers", "volume", "amount")
        },
    })


@router.post("/market-rankings/refresh", response_model=ApiEnvelope[ActionOutcomeDTO])
def refresh_market_rankings(
    request: Request,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    """Explicitly refresh all ranking tabs from AKShare and persist the result."""

    return _outcome_or_not_found(_actions(request, repository, settings).refresh_market_rankings())


@router.post("/stocks/{ts_code}/refresh", response_model=ApiEnvelope[ActionOutcomeDTO])
def refresh_stock(
    ts_code: str,
    request: Request,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    return _outcome_or_not_found(_actions(request, repository, settings).refresh_stock(_canonical_ts_code(ts_code)))


@router.post("/stocks/{ts_code}/intraday-bars/refresh", response_model=ApiEnvelope[ActionOutcomeDTO])
def refresh_intraday_bars(
    ts_code: str,
    request: Request,
    period: str = Query(default="5", pattern=r"^(1|5|15|30|60)$"),
    session_date: date | None = Query(default=None),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    """The sole browser route allowed to request and cache AKShare intraday data."""

    return _outcome_or_not_found(
        _actions(request, repository, settings).refresh_intraday(
            _canonical_ts_code(ts_code), period=period, session_date=session_date,
        )
    )


@router.post("/stocks/{ts_code}/research-runs", response_model=ApiEnvelope[ActionOutcomeDTO])
def generate_research(
    ts_code: str,
    request: Request,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    return _outcome_or_not_found(_actions(request, repository, settings).generate_research(_canonical_ts_code(ts_code)))
