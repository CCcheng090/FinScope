"""Local notification feed and explicit idempotent read actions."""

from fastapi import APIRouter, Depends, HTTPException, Query

from finscope.api.deps import get_current_user, get_repository
from finscope.api.schemas.actions import NotificationReadAllDTO, NotificationReadDTO
from finscope.api.schemas.common import ApiEnvelope
from finscope.api.schemas.notifications import NotificationListDTO
from finscope.services.auth import CurrentUser
from finscope.services.read_models import notification_dto
from finscope.storage import SQLiteRepository

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=ApiEnvelope[NotificationListDTO])
def list_notifications(
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=100),
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[NotificationListDTO]:
    return ApiEnvelope[NotificationListDTO](data={"items": [
        notification_dto(item)
        for item in repository.list_notifications(
            unread_only=unread_only, limit=limit, user_id=user.user_id,
        )
    ]})


@router.post("/{notification_id}/read", response_model=ApiEnvelope[NotificationReadDTO])
def mark_notification_read(
    notification_id: str,
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[NotificationReadDTO]:
    try:
        changed = repository.mark_notification_read(notification_id, user_id=user.user_id)
    except KeyError as exc:
        raise HTTPException(status_code=404) from exc
    return ApiEnvelope[NotificationReadDTO](data={"notification_id": notification_id, "changed": changed})


@router.post("/read-all", response_model=ApiEnvelope[NotificationReadAllDTO])
def mark_all_notifications_read(
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[NotificationReadAllDTO]:
    return ApiEnvelope[NotificationReadAllDTO](
        data={"changed_count": repository.mark_all_notifications_read(user_id=user.user_id)}
    )
