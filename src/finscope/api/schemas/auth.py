"""Pydantic DTOs for authentication and invite-code management routes."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AuthModeDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    auth_required: bool
    registration_mode: Literal["invite_only"] = "invite_only"


class UserProfileDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: str
    email: str
    display_name: str
    role: Literal["user", "admin"]


class AuthSessionDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: UserProfileDTO


class LogoutDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    logged_out: bool = True


class RegisterRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(default="", max_length=40)
    invite_code: str = Field(min_length=3, max_length=48)


class LoginRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=1, max_length=128)


class InviteCodeDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    max_uses: int
    used_count: int
    note: str
    expires_at: str | None
    revoked_at: str | None
    created_at: str
    active: bool


class InviteCodeListDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[InviteCodeDTO]


class InviteCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    max_uses: int = Field(default=5, ge=1, le=500)
    expires_days: int | None = Field(default=30, ge=1, le=365)
    note: str = Field(default="", max_length=120)


class InviteRevokeDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    revoked: bool
