"""Safe archive DTOs.  They omit raw prompts and private execution details."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class ResearchRunListItemDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    ts_code: str
    name: str
    model_name: str
    prompt_version: str
    created_at: datetime
    snapshot_state: str


class ResearchRunDetailDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    ts_code: str
    name: str
    scorecard_id: str | None
    model_name: str
    prompt_version: str
    created_at: datetime
    snapshot_state: str
    brief: dict[str, object]
    snapshot: dict[str, object] | None


class ResearchRunListDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[ResearchRunListItemDTO]


class ResearchRunDeleteDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    run_id: str
    deleted: bool


class ResearchJobDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    job_id: str
    ts_code: str
    name: str
    status: str
    stage: str
    run_id: str | None = None
    notification_id: str | None = None
    error_code: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime


class ResearchJobListDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[ResearchJobDTO]
