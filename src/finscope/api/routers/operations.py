"""Read-only operational status endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from finscope.api.deps import get_repository, get_settings
from finscope.api.schemas.common import ApiEnvelope
from finscope.api.schemas.operations import HealthDTO, LatestCsi300RefreshDTO, LatestScanDTO
from finscope.services.read_models import latest_scan
from finscope.config import Settings
from finscope.storage import SQLiteRepository


router = APIRouter(prefix="/operations", tags=["operations"])


def _latest_scan_summary(repository: SQLiteRepository) -> dict[str, str | None] | None:
    latest = repository.latest_scheduled_scan_run()
    if latest is None:
        return None
    return {
        "status": latest.status,
        "scope": latest.scope,
        "trading_date": latest.trading_date,
        "error_code": latest.error_code,
    }


def _health_state(*, daily_bar_count: int, latest_scan: dict[str, str | None] | None) -> str:
    if latest_scan is not None and latest_scan["status"] == "failed":
        return "scheduled_failed"
    if latest_scan is not None and latest_scan["status"] == "running":
        return "scheduled_running"
    return "cache_ready" if daily_bar_count else "no_cache"


@router.get("/health", response_model=ApiEnvelope[HealthDTO])
def get_health(
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[HealthDTO]:
    """Report local cache status without contacting any provider or LLM."""

    daily_bar_count = repository.count_daily_bars()
    latest_cache_at = repository.latest_data_time()
    latest_scan = _latest_scan_summary(repository)
    return ApiEnvelope[HealthDTO](
        data={
            "schema_ready": True,
            "daily_bar_count": daily_bar_count,
            "latest_cache_at": latest_cache_at.isoformat() if latest_cache_at else None,
            "latest_scheduled_scan": latest_scan,
            "state": _health_state(
                daily_bar_count=daily_bar_count,
                latest_scan=latest_scan,
            ),
            "app_version": settings.app_version,
        }
    )


@router.get("/scans/latest", response_model=ApiEnvelope[LatestScanDTO])
def get_latest_scan(repository: SQLiteRepository = Depends(get_repository)) -> ApiEnvelope[LatestScanDTO]:
    """Return the persisted ledger row only; this endpoint never runs a scan."""

    return ApiEnvelope[LatestScanDTO](data={"latest_scheduled_scan": latest_scan(repository)})


@router.get("/csi300-refresh/latest", response_model=ApiEnvelope[LatestCsi300RefreshDTO])
def get_latest_csi300_refresh(
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[LatestCsi300RefreshDTO]:
    """Return only the retained CSI 300 refresh ledger; no action/provider/LLM."""

    latest = repository.get_latest_csi300_cache_refresh_run()
    if latest is None:
        payload = None
    else:
        payload = {
            "run_id": latest.run_id,
            "status": latest.status,
            "total_count": latest.total_count,
            "succeeded_count": latest.succeeded_count,
            "partial_count": latest.partial_count,
            "failed_count": latest.failed_count,
            "skipped_count": latest.skipped_count,
            "created_at": latest.created_at,
            "started_at": latest.started_at,
            "completed_at": latest.completed_at,
            "updated_at": latest.updated_at,
            "error_code": latest.error_code,
        }
    return ApiEnvelope[LatestCsi300RefreshDTO](data={"latest_csi300_refresh": payload})
