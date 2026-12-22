"""Pydantic DTOs for authentication and invite-code management routes."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class BriefQuotaDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    total: int
    used: int
    reserved: int
    remaining: int | None
    unlimited: bool


class AuthModeDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    auth_required: bool
    deployment_mode: Literal["local", "cloud"]
    default_trial_brief_quota: int
    registration_mode: Literal["invite_only"] = "invite_only"


class UserProfileDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    user_id: str
    email: str
    display_name: str
    role: Literal["user", "admin"]
    brief_quota: BriefQuotaDTO


class UserAdminSummaryDTO(UserProfileDTO):
    is_active: bool
    invited_by_code: str | None
    created_at: str
    last_login_at: str | None


class UserListDTO(BaseModel):
    items: list[UserAdminSummaryDTO]


class UserQuotaAdjustRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    delta: int | None = Field(default=None, ge=-1000, le=1000, strict=True)
    set_total: int | None = Field(default=None, ge=0, le=10000, strict=True)
    note: str = Field(default="", max_length=120)

    @model_validator(mode="after")
    def validate_adjustment(self):
        if (self.delta is None) == (self.set_total is None) or self.delta == 0:
            raise ValueError("Specify either a nonzero delta or set_total")
        return self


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
    initial_brief_quota: int | None = None


class InviteCodeListDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    items: list[InviteCodeDTO]


class InviteCreateRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    initial_brief_quota: int | None = Field(default=None, ge=0, le=1000, strict=True)
    max_uses: int = Field(default=5, ge=1, le=500)
    expires_days: int | None = Field(default=30, ge=1, le=365)
    note: str = Field(default="", max_length=120)


class InviteRevokeDTO(BaseModel):
    model_config = ConfigDict(frozen=True)

    code: str
    revoked: bool
