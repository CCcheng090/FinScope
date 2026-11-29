"""Public notification DTOs."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class NotificationDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    notification_id: str
    ts_code: str
    category: str
    title: str
    body: str
    created_at: datetime
    read_at: datetime | None


class NotificationListDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[NotificationDTO]
