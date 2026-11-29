"""Shared, deliberately small response schemas for the HTTP API."""

from __future__ import annotations

from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict


class ApiError(BaseModel):
    """A safe error exposed to browser clients.

    Internal exception text is intentionally excluded: it may contain local
    paths, provider request data, or credentials.
    """

    model_config = ConfigDict(frozen=True)

    code: str
    message: str


PayloadT = TypeVar("PayloadT")


class ApiEnvelope(BaseModel, Generic[PayloadT]):
    """Stable envelope used by all versioned API endpoints."""

    data: PayloadT | None = None
    error: ApiError | None = None
