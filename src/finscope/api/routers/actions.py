"""Explicit, user-triggered operation endpoints."""

from __future__ import annotations

from datetime import date, datetime
from threading import Thread
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from finscope.api.deps import (
    get_current_user,
    get_redis,
    get_repository,
    get_settings,
    require_admin,
)
from finscope.api.routers.stocks import _canonical_ts_code
from finscope.api.schemas.actions import ActionOutcomeDTO
from finscope.api.schemas.common import ApiEnvelope
from finscope.api.schemas.market_rankings import MarketRankingsDTO
from finscope.config import Settings
from finscope.infra.redis_client import RedisService
from finscope.services.actions import ActionService
from finscope.services.auth import AuthError, CurrentUser
from finscope.services.csi300_cache_refresh import Csi300CacheRefreshService
from finscope.storage import (
    DEFAULT_LOCAL_USER_ID,
    Csi300CacheRefreshLeaseActiveError,
    SQLiteRepository,
)


router = APIRouter(tags=["actions"])


def _actions(
    request: Request,
    repository: SQLiteRepository,
    settings: Settings,
    *,
    user_id: str = DEFAULT_LOCAL_USER_ID,
) -> ActionService:
    """Allow tests/hosts to inject a safe adapter without provider creation at GET time."""

    supplied = getattr(request.app.state, "action_service", None)
    if supplied is not None:
        return supplied
    from finscope.services.runtime_settings import resolve_effective_settings

    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective, _, _ = resolve_effective_settings(base_settings, repository, user_id=user_id)
    return ActionService(repository, effective, user_id=user_id)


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
    _: CurrentUser = Depends(require_admin),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    return _outcome_or_not_found(_actions(request, repository, settings).run_cache_scan())


@router.post("/scans/cache/recompute", response_model=ApiEnvelope[ActionOutcomeDTO])
def recompute_cache_scores(
    request: Request,
    _: CurrentUser = Depends(require_admin),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    return _outcome_or_not_found(_actions(request, repository, settings).recompute_cache_scores())


@router.post("/scans/csi300/refresh", response_model=ApiEnvelope[ActionOutcomeDTO])
def start_csi300_refresh(
    request: Request,
    _: CurrentUser = Depends(require_admin),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    """Explicitly create and dispatch one durable, two-worker CSI 300 refresh."""

    from finscope.services.actions import ActionOutcome

    actions = _actions(request, repository, settings)
    if not actions.settings.has_tushare_token:
        return _outcome_or_not_found(ActionOutcome(
            "csi300_cache_refresh", "unavailable", "provider_not_configured",
        ))
    service = _csi300_refresh_service(request, repository, actions.settings)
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
    _: CurrentUser = Depends(require_admin),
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
    _: CurrentUser = Depends(require_admin),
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
    _: CurrentUser = Depends(get_current_user),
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
    _: CurrentUser = Depends(require_admin),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    """Explicitly refresh all ranking tabs from AKShare and persist the result."""

    return _outcome_or_not_found(_actions(request, repository, settings).refresh_market_rankings())


@router.post("/stocks/{ts_code}/refresh", response_model=ApiEnvelope[ActionOutcomeDTO])
def refresh_stock(
    ts_code: str,
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    return _outcome_or_not_found(
        _actions(request, repository, settings, user_id=user.user_id).refresh_stock(
            _canonical_ts_code(ts_code)
        )
    )


@router.post("/stocks/{ts_code}/intraday-bars/refresh", response_model=ApiEnvelope[ActionOutcomeDTO])
def refresh_intraday_bars(
    ts_code: str,
    request: Request,
    period: str = Query(default="5", pattern=r"^(1|5|15|30|60)$"),
    session_date: date | None = Query(default=None),
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    """The sole browser route allowed to request and cache AKShare intraday data."""

    return _outcome_or_not_found(
        _actions(request, repository, settings, user_id=user.user_id).refresh_intraday(
            _canonical_ts_code(ts_code), period=period, session_date=session_date,
        )
    )


@router.post("/operations/warmup", response_model=ApiEnvelope[ActionOutcomeDTO])
def trigger_market_warmup(
    request: Request,
    force: bool = Query(default=False),
    _: CurrentUser = Depends(require_admin),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[ActionOutcomeDTO]:
    """Explicitly trigger one single-flight fast cross-sectional full-market warmup."""

    from finscope.services.actions import ActionOutcome

    coordinator = getattr(request.app.state, "warmup_coordinator", None)
    if coordinator is None and settings.task_backend == "celery":
        from finscope.workers.tasks import run_market_warmup_task

        task = run_market_warmup_task.apply_async(
            kwargs={"force": force}, queue="market.scheduled",
        )
        return _outcome_or_not_found(
            ActionOutcome(
                "market_warmup",
                "queued",
                details={
                    "state": "syncing",
                    "stage": "queued",
                    "stage_label": "已投递后台全市场预热队列",
                    "task_id": str(getattr(task, "id", "")),
                },
            )
        )
    if coordinator is None:
        from finscope.services.fast_market_sync import WarmupCoordinator

        coordinator = WarmupCoordinator(
            repository_factory=lambda: repository,
            settings=settings,
        )
        request.app.state.warmup_coordinator = coordinator
    status = coordinator.trigger_async(force=force)
    return _outcome_or_not_found(
        ActionOutcome("market_warmup", "queued", details=status.as_dict())
    )


def _persist_research_failure_notification(
    *,
    repository: SQLiteRepository,
    job_id: str,
    ts_code: str,
    stock_name: str,
    error_code: str | None,
    user_id: str = DEFAULT_LOCAL_USER_ID,
) -> str | None:
    """Persist one actionable failure notice in the Notification Center."""

    try:
        from finscope.services.runtime_settings import describe_research_error

        short_title, detail = describe_research_error(error_code)
        label = f"{stock_name}（{ts_code}）" if stock_name else ts_code
        notice = repository.add_notification(
            ts_code=ts_code,
            category="research",
            title=f"简报未完成 · {short_title}",
            body=f"{label}：{detail}原有评分卡与缓存未被修改。",
            dedupe_key=f"research-failed:{job_id}",
            user_id=user_id,
        )
        return str(notice.notification_id)
    except Exception:
        return None


def _run_async_research_job(
    *,
    job_id: str,
    ts_code: str,
    stock_name: str = "",
    repository: SQLiteRepository,
    action_service: ActionService,
    user_id: str = DEFAULT_LOCAL_USER_ID,
) -> None:
    try:
        repository.update_research_job(
            job_id, status="running", stage="generating", started_at=datetime.now(),
        )
        try:
            outcome = action_service.generate_research(ts_code, enrich_if_needed=True)
        except TypeError:
            outcome = action_service.generate_research(ts_code)
        if outcome.status == "succeeded":
            details = outcome.details or {}
            repository.update_research_job(
                job_id,
                status="succeeded",
                stage="completed",
                run_id=str(details["run_id"]) if details.get("run_id") else None,
                notification_id=str(details["notification_id"]) if details.get("notification_id") else None,
                completed_at=datetime.now(),
            )
        else:
            resolved_error_code = outcome.error_code or outcome.status
            notification_id = _persist_research_failure_notification(
                repository=repository,
                job_id=job_id,
                ts_code=ts_code,
                stock_name=stock_name,
                error_code=resolved_error_code,
                user_id=user_id,
            )
            repository.update_research_job(
                job_id,
                status="failed",
                stage="failed",
                notification_id=notification_id,
                error_code=resolved_error_code,
                completed_at=datetime.now(),
            )
    except Exception:
        try:
            notification_id = _persist_research_failure_notification(
                repository=repository,
                job_id=job_id,
                ts_code=ts_code,
                stock_name=stock_name,
                error_code="research_failed",
                user_id=user_id,
            )
            repository.update_research_job(
                job_id,
                status="failed",
                stage="failed",
                notification_id=notification_id,
                error_code="research_failed",
                completed_at=datetime.now(),
            )
        except Exception:
            pass


@router.post("/stocks/{ts_code}/research-runs", response_model=ApiEnvelope[ActionOutcomeDTO])
def generate_research(
    ts_code: str,
    request: Request,
    async_mode: bool = Query(default=False),
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
    redis: RedisService = Depends(get_redis),
) -> ApiEnvelope[ActionOutcomeDTO]:
    code = _canonical_ts_code(ts_code)
    actions = _actions(request, repository, settings, user_id=user.user_id)
    if not async_mode:
        return _outcome_or_not_found(actions.generate_research(code))

    from finscope.services.actions import ActionOutcome

    # Verify security exists before queuing
    security = None
    try:
        security = repository.get_watchlist_entry(code, user_id=user.user_id)
    except KeyError:
        security = repository.get_security(code)
    if security is None:
        raise HTTPException(status_code=404)
    has_injected_service = getattr(request.app.state, "action_service", None) is not None
    if not has_injected_service and not actions.settings.can_use_llm:
        return _outcome_or_not_found(ActionOutcome("research", "unavailable", "llm_not_configured"))

    active_count = repository.count_active_research_jobs(user_id=user.user_id)
    if active_count >= settings.max_concurrent_jobs_per_user:
        raise AuthError(
            "too_many_active_jobs",
            f"当前已有 {active_count} 个深度简报任务正在执行，请等待完成后再提交。",
            status_code=429,
        )

    job = repository.create_research_job(
        job_id=f"research-job-{uuid4().hex[:12]}",
        ts_code=code,
        name=security.name,
        user_id=user.user_id,
    )

    if settings.task_backend == "celery" and not has_injected_service:
        from finscope.workers.tasks import run_research_job_task

        run_research_job_task.apply_async(
            kwargs={
                "job_id": job.job_id,
                "user_id": user.user_id,
                "ts_code": code,
                "stock_name": security.name,
            },
            queue="llm.research",
        )
    else:
        def _thread_runner() -> None:
            _run_async_research_job(
                job_id=job.job_id,
                ts_code=code,
                stock_name=security.name,
                repository=repository,
                action_service=actions,
                user_id=user.user_id,
            )
            try:
                latest = repository.get_research_job(job.job_id, user_id=user.user_id)
                if latest is not None:
                    from finscope.services.read_models import research_job_dto

                    redis.publish_job_event(job.job_id, research_job_dto(latest))
            except Exception:
                pass

        Thread(
            target=_thread_runner,
            daemon=True,
            name=f"finscope-research-{job.job_id[:16]}",
        ).start()
    return _outcome_or_not_found(
        ActionOutcome(
            "research",
            "queued",
            details={"job_id": job.job_id, "ts_code": code, "name": security.name},
        )
    )
