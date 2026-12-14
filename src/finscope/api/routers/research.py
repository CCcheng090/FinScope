"""Immutable, local research archive routes."""

from fastapi import APIRouter, Depends, HTTPException, Query

from finscope.api.deps import get_repository
from finscope.api.schemas.common import ApiEnvelope
from finscope.api.schemas.research import (
    ResearchJobDTO,
    ResearchJobListDTO,
    ResearchRunDeleteDTO,
    ResearchRunDetailDTO,
    ResearchRunListDTO,
)
from finscope.api.schemas.actions import NotificationReadDTO
from finscope.api.routers.stocks import _canonical_ts_code
from finscope.services.read_models import archived_run_detail, archived_run_summary, research_job_dto
from finscope.storage import SQLiteRepository

router = APIRouter(prefix="/research-runs", tags=["research"])


@router.post("/{run_id}/notification/read", response_model=ApiEnvelope[NotificationReadDTO])
def mark_research_completion_notification_read(
    run_id: str, repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[NotificationReadDTO]:
    """Acknowledge the completion notice only after its frozen brief is opened."""

    try:
        notification = repository.mark_research_completion_notification_read(run_id)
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
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ResearchRunListDTO]:
    normalized_code = _canonical_ts_code(ts_code) if ts_code is not None else None
    return ApiEnvelope[ResearchRunListDTO](data={"items": [
        archived_run_summary(item)
        for item in repository.list_scorecard_research_runs(ts_code=normalized_code, limit=limit)
    ]})


@router.get("/jobs", response_model=ApiEnvelope[ResearchJobListDTO])
def list_research_jobs(
    ts_code: str | None = Query(default=None, max_length=16),
    limit: int = Query(default=20, ge=1, le=50),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ResearchJobListDTO]:
    normalized = _canonical_ts_code(ts_code) if ts_code is not None else None
    return ApiEnvelope[ResearchJobListDTO](
        data={"items": [research_job_dto(job) for job in repository.list_research_jobs(ts_code=normalized, limit=limit)]}
    )


@router.get("/jobs/{job_id}", response_model=ApiEnvelope[ResearchJobDTO])
def get_research_job(
    job_id: str,
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ResearchJobDTO]:
    job = repository.get_research_job(job_id)
    if job is None:
        raise HTTPException(status_code=404)
    return ApiEnvelope[ResearchJobDTO](data=research_job_dto(job))


@router.get("/{run_id}", response_model=ApiEnvelope[ResearchRunDetailDTO])
def get_research_run(run_id: str, repository: SQLiteRepository = Depends(get_repository)) -> ApiEnvelope[ResearchRunDetailDTO]:
    try:
        return ApiEnvelope[ResearchRunDetailDTO](data=archived_run_detail(repository.get_scorecard_research_run(run_id)))
    except KeyError as exc:
        raise HTTPException(status_code=404) from exc


@router.delete("/{run_id}", response_model=ApiEnvelope[ResearchRunDeleteDTO])
def delete_research_run(run_id: str, repository: SQLiteRepository = Depends(get_repository)) -> ApiEnvelope[ResearchRunDeleteDTO]:
    """Delete only the requested local research archive and its embedded snapshot."""

    try:
        repository.delete_scorecard_research_run(run_id)
    except KeyError as exc:
        raise HTTPException(status_code=404) from exc
    return ApiEnvelope[ResearchRunDeleteDTO](data={"run_id": run_id, "deleted": True})
