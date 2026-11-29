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
