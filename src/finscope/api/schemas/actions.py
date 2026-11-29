"""Safe responses for explicitly user-triggered operations."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class ActionOutcomeDTO(BaseModel):
    """A small outcome that never serializes exception text or credentials."""

    model_config = ConfigDict(frozen=True)

    operation: str
    status: str
    error_code: str | None = None
    details: dict[str, Any] = {}


class NotificationReadDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    notification_id: str
    changed: bool


class NotificationReadAllDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    changed_count: int
