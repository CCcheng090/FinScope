"""Immutable, local research archive routes."""

import asyncio
import json
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse

from finscope.api.deps import get_current_user, get_redis, get_repository
from finscope.api.routers.stocks import _canonical_ts_code
from finscope.api.schemas.actions import NotificationReadDTO
from finscope.api.schemas.common import ApiEnvelope
from finscope.api.schemas.research import (
    ResearchJobDTO,
    ResearchJobListDTO,
    ResearchRunDeleteDTO,
    ResearchRunDetailDTO,
    ResearchRunListDTO,
)
from finscope.infra.redis_client import RedisService
from finscope.services.auth import CurrentUser
from finscope.services.read_models import archived_run_detail, archived_run_summary, research_job_dto
from finscope.storage import SQLiteRepository

router = APIRouter(prefix="/research-runs", tags=["research"])


@router.post("/{run_id}/notification/read", response_model=ApiEnvelope[NotificationReadDTO])
def mark_research_completion_notification_read(
    run_id: str,
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[NotificationReadDTO]:
    """Acknowledge the completion notice only after its frozen brief is opened."""

    try:
        notification = repository.mark_research_completion_notification_read(
            run_id, user_id=user.user_id,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404) from exc
    return ApiEnvelope[NotificationReadDTO](data={
        "notification_id": notification.notification_id,
        "changed": notification.read_at is not None,
    })


@router.get("", response_model=ApiEnvelope[ResearchRunListDTO])
def list_research_runs(
    ts_code: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=50, ge=1, le=100),
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ResearchRunListDTO]:
    normalized_code = _canonical_ts_code(ts_code) if ts_code is not None else None
    return ApiEnvelope[ResearchRunListDTO](data={"items": [
        archived_run_summary(item)
        for item in repository.list_scorecard_research_runs(
            ts_code=normalized_code, limit=limit, user_id=user.user_id,
        )
    ]})


@router.get("/jobs", response_model=ApiEnvelope[ResearchJobListDTO])
def list_research_jobs(
    ts_code: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=20, ge=1, le=50),
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ResearchJobListDTO]:
    normalized = _canonical_ts_code(ts_code) if ts_code is not None else None
    return ApiEnvelope[ResearchJobListDTO](
        data={
            "items": [
                research_job_dto(job)
                for job in repository.list_research_jobs(
                    ts_code=normalized, limit=limit, user_id=user.user_id,
                )
            ]
        }
    )


@router.get("/jobs/{job_id}", response_model=ApiEnvelope[ResearchJobDTO])
def get_research_job(
    job_id: str,
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ResearchJobDTO]:
    job = repository.get_research_job(job_id, user_id=user.user_id)
    if job is None:
        raise HTTPException(status_code=404)
    return ApiEnvelope[ResearchJobDTO](data=research_job_dto(job))


@router.get("/jobs/{job_id}/stream")
async def stream_research_job(
    job_id: str,
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
    redis: RedisService = Depends(get_redis),
) -> StreamingResponse:
    """Stream real-time research job progress via SSE (Redis Pub/Sub with DB poll fallback)."""

    initial = repository.get_research_job(job_id, user_id=user.user_id)
    if initial is None:
        raise HTTPException(status_code=404)

    async def event_stream():
        last_signature: tuple[str, str, str | None, str | None] | None = None

        def _format_event(payload: dict[str, object]) -> str:
            return f"event: job\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"

        initial_payload = research_job_dto(initial)
        last_signature = (
            initial.status,
            initial.stage,
            initial.run_id,
            initial.error_code,
        )
        yield _format_event(initial_payload)
        if initial.status in {"succeeded", "failed"}:
            return

        pubsub = redis.subscribe_job_events(job_id)
        deadline = time.monotonic() + 300.0
        last_heartbeat = time.monotonic()
        try:
            while time.monotonic() < deadline:
                if pubsub is not None:
                    msg = await asyncio.to_thread(pubsub.get_message, timeout=1.0)
                    if msg and msg.get("type") == "message":
                        raw = msg.get("data")
                        if isinstance(raw, str):
                            try:
                                parsed = json.loads(raw)
                                sig = (
                                    str(parsed.get("status") or ""),
                                    str(parsed.get("stage") or ""),
                                    parsed.get("run_id"),
                                    parsed.get("error_code"),
                                )
                                if sig != last_signature:
                                    last_signature = sig
                                    yield _format_event(parsed)
                                if sig[0] in {"succeeded", "failed"}:
                                    return
                            except json.JSONDecodeError:
                                pass
                else:
                    await asyncio.sleep(1.0)

                current = repository.get_research_job(job_id, user_id=user.user_id)
                if current is None:
                    return
                sig = (current.status, current.stage, current.run_id, current.error_code)
                if sig != last_signature:
                    last_signature = sig
                    yield _format_event(research_job_dto(current))
                if current.status in {"succeeded", "failed"}:
                    return

                now_mono = time.monotonic()
                if now_mono - last_heartbeat >= 15.0:
                    last_heartbeat = now_mono
                    yield ": keep-alive\n\n"
        finally:
            if pubsub is not None:
                try:
                    pubsub.close()
                except Exception:
                    pass

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/{run_id}", response_model=ApiEnvelope[ResearchRunDetailDTO])
def get_research_run(
    run_id: str,
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ResearchRunDetailDTO]:
    try:
        return ApiEnvelope[ResearchRunDetailDTO](
            data=archived_run_detail(
                repository.get_scorecard_research_run(run_id, user_id=user.user_id)
            )
        )
    except KeyError as exc:
        raise HTTPException(status_code=404) from exc


@router.delete("/{run_id}", response_model=ApiEnvelope[ResearchRunDeleteDTO])
def delete_research_run(
    run_id: str,
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ResearchRunDeleteDTO]:
    """Delete only the requested local research archive and its embedded snapshot."""

    try:
        repository.delete_scorecard_research_run(run_id, user_id=user.user_id)
    except KeyError as exc:
        raise HTTPException(status_code=404) from exc
    return ApiEnvelope[ResearchRunDeleteDTO](data={"run_id": run_id, "deleted": True})
