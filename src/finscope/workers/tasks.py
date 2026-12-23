"""Distributed Celery tasks for LLM research generation, market warmup, and job recovery.

Security invariant: task payloads NEVER contain API keys, Tushare tokens, or
passwords. Every task receives only durable identifiers (``job_id``, ``user_id``,
``ts_code``) and decrypts the user's BYOK credentials just-in-time from DB.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from time import perf_counter
from typing import Any

from finscope.config import Settings
from finscope.infra.redis_client import RedisService
from finscope.services.actions import ActionService, generate_claimed_research
from finscope.services.read_models import research_job_dto
from finscope.services.research_telemetry import (
    elapsed, emit_research_timing, research_telemetry_scope,
)
from finscope.services.runtime_settings import (
    describe_research_error,
    resolve_effective_settings,
)
from finscope.storage import DEFAULT_LOCAL_USER_ID, SQLiteRepository, create_repository
from finscope.workers.celery_app import celery_app


def _publish_job_state(
    redis: RedisService | None,
    repository: SQLiteRepository,
    job_id: str,
    user_id: str,
) -> None:
    if redis is None:
        return
    try:
        job = repository.get_research_job(job_id, user_id=user_id)
        if job is not None:
            redis.publish_job_event(job_id, research_job_dto(job))
    except Exception:
        pass


def persist_research_failure_notification(
    *,
    repository: SQLiteRepository,
    job_id: str,
    ts_code: str,
    stock_name: str,
    error_code: str | None,
    user_id: str = DEFAULT_LOCAL_USER_ID,
) -> str | None:
    """Persist one actionable failure notice in the user's Notification Center."""

    try:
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


def execute_research_job(
    *,
    job_id: str,
    user_id: str,
    ts_code: str,
    stock_name: str = "",
    repository: SQLiteRepository | None = None,
    settings: Settings | None = None,
    redis: RedisService | None = None,
    action_service: ActionService | None = None,
) -> dict[str, Any]:
    """Execute one asynchronous research brief job with single-flight stock enrichment."""

    base_settings = settings or Settings.from_env()
    repo = repository or create_repository(base_settings)
    redis_client = redis or RedisService(base_settings.redis_url)

    with research_telemetry_scope(settings=base_settings, job_id=job_id, ts_code=ts_code) as timing:
        def publish():
            start = perf_counter()
            _publish_job_state(redis_client, repo, job_id, user_id)
            timing.publish_ms += elapsed(start)

        claimed = repo.claim_research_job(job_id, user_id=user_id, ts_code=ts_code)
        timing.claim("celery", claimed, lambda: repo.get_research_job(job_id, user_id=user_id))
        if not claimed:
            existing = repo.get_research_job(job_id, user_id=user_id)
            return {"job_id": job_id, "status": existing.status if existing else "not_found"}

        try:
            publish()

            if action_service is None:
                effective, _, _ = resolve_effective_settings(
                    base_settings, repo, user_id=user_id,
                )
                timing.configure(effective)
                service = ActionService(repo, effective, user_id=user_id)
                entry = service._resolve_stock_entry(ts_code)
                if entry is not None:
                    # Single-flight distributed lock prevents thundering-herd F10/news
                    # refreshes when multiple users query the same stock simultaneously.
                    with redis_client.distributed_lock(f"enrich:{ts_code}", ttl_seconds=120) as acquired:
                        if acquired:
                            try:
                                service._enrich_stock_before_research(entry)
                            except Exception:
                                pass
            else:
                service = action_service
            if not repo.begin_research_generation(job_id, user_id=user_id):
                current = repo.get_research_job(job_id, user_id=user_id)
                return {"job_id": job_id, "status": current.status if current else "not_found"}
            publish()
            outcome = generate_claimed_research(
                service, repo, job_id, ts_code, enrich_if_needed=action_service is not None,
            )
            if outcome.status == "aborted":
                current = repo.get_research_job(job_id, user_id=user_id)
                return {"job_id": job_id, "status": current.status if current else "not_found"}
            if outcome.status == "succeeded":
                publish()
                return {"job_id": job_id, "status": "succeeded", "run_id": (outcome.details or {}).get("run_id")}

            resolved_error_code = outcome.error_code or outcome.status
            notification_id = persist_research_failure_notification(
                repository=repo,
                job_id=job_id,
                ts_code=ts_code,
                stock_name=stock_name,
                error_code=resolved_error_code,
                user_id=user_id,
            )
            repo.update_research_job(
                job_id,
                status="failed",
                stage="failed",
                notification_id=notification_id,
                error_code=resolved_error_code,
                completed_at=datetime.now(),
            )
            publish()
            return {"job_id": job_id, "status": "failed", "error_code": resolved_error_code}
        except Exception:
            try:
                notification_id = persist_research_failure_notification(
                    repository=repo,
                    job_id=job_id,
                    ts_code=ts_code,
                    stock_name=stock_name,
                    error_code="research_failed",
                    user_id=user_id,
                )
                repo.update_research_job(
                    job_id,
                    status="failed",
                    stage="failed",
                    notification_id=notification_id,
                    error_code="research_failed",
                    completed_at=datetime.now(),
                )
                publish()
            except Exception:
                pass
            return {"job_id": job_id, "status": "failed", "error_code": "research_failed"}


def execute_market_warmup(
    *,
    force: bool = False,
    repository: SQLiteRepository | None = None,
    settings: Settings | None = None,
    redis: RedisService | None = None,
) -> dict[str, Any]:
    """Run one single-flight full-market warmup and invalidate shared market caches."""

    from finscope.services.fast_market_sync import WarmupCoordinator

    base_settings = settings or Settings.from_env()
    repo = repository or create_repository(base_settings)
    redis_client = redis or RedisService(base_settings.redis_url)

    with redis_client.distributed_lock("warmup:global", ttl_seconds=600) as acquired:
        if not acquired:
            return {"status": "skipped", "reason": "warmup_lock_active"}
        effective, _, _ = resolve_effective_settings(base_settings, repo)
        coordinator = WarmupCoordinator(
            repository_factory=lambda: repo,
            settings=effective,
        )
        status = coordinator.run_sync(force=force)
        redis_client.cache_delete_prefix("screener:")
        redis_client.cache_delete_prefix("hot:")
        return status.as_dict()


def recover_stale_research_jobs(
    repository: SQLiteRepository,
    *,
    stale_minutes: int = 15,
    redis: RedisService | None = None,
) -> int:
    """Mark stale queued/running jobs as timed-out so user concurrency slots never leak."""

    cutoff = datetime.now() - timedelta(minutes=max(1, int(stale_minutes)))
    stale_jobs = repository.list_stale_active_research_jobs(older_than=cutoff)
    recovered = 0
    for job in stale_jobs:
        # Recheck freshness under the same lock that refunds the reservation.
        completed = datetime.now()
        result = repository.update_research_job(
            job.job_id, status="failed", stage="failed", error_code="llm_timeout",
            completed_at=completed, stale_before=cutoff,
        )
        if result.status != "failed" or result.completed_at != completed:
            continue
        notification_id = persist_research_failure_notification(
            repository=repository,
            job_id=job.job_id,
            ts_code=job.ts_code,
            stock_name=job.name,
            error_code="llm_timeout",
            user_id=job.user_id,
        )
        if notification_id:
            repository.update_research_job(job.job_id, notification_id=notification_id)
        _publish_job_state(redis, repository, job.job_id, job.user_id)
        emit_research_timing("job_stale_recovered", job_id=job.job_id, ts_code=job.ts_code,
                             stale_minutes=max(1, int(stale_minutes)), error_code="llm_timeout")
        recovered += 1
    return recovered


@celery_app.task(name="finscope.workers.tasks.run_research_job_task", queue="llm.research")
def run_research_job_task(
    job_id: str,
    user_id: str,
    ts_code: str,
    stock_name: str = "",
) -> dict[str, Any]:
    """Celery entrypoint for per-user BYOK research brief generation."""

    return execute_research_job(
        job_id=job_id,
        user_id=user_id,
        ts_code=ts_code,
        stock_name=stock_name,
    )


@celery_app.task(name="finscope.workers.tasks.run_market_warmup_task", queue="market.scheduled")
def run_market_warmup_task(force: bool = False) -> dict[str, Any]:
    """Celery entrypoint for scheduled / admin-triggered full-market EOD warmup."""

    return execute_market_warmup(force=force)


@celery_app.task(name="finscope.workers.tasks.recover_stale_research_jobs_task", queue="market.scheduled")
def recover_stale_research_jobs_task(stale_minutes: int = 15) -> dict[str, int]:
    """Celery Beat periodic cleanup for jobs orphaned by worker crashes/restarts."""

    settings = Settings.from_env()
    repo = create_repository(settings)
    redis_client = RedisService(settings.redis_url)
    count = recover_stale_research_jobs(repo, stale_minutes=stale_minutes, redis=redis_client)
    return {"recovered": count}
