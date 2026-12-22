"""Authentication, session refresh, and admin invite-code routes."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from finscope.api.deps import (
    get_current_user,
    get_redis,
    get_repository,
    get_settings,
    require_admin,
)
from finscope.api.schemas.auth import (
    AuthModeDTO,
    AuthSessionDTO,
    InviteCodeDTO,
    InviteCodeListDTO,
    InviteCreateRequest,
    InviteRevokeDTO,
    LoginRequest,
    LogoutDTO,
    RegisterRequest,
    UserProfileDTO,
    UserListDTO,
    UserAdminSummaryDTO,
    UserQuotaAdjustRequest,
)
from finscope.api.schemas.common import ApiEnvelope
from finscope.config import Settings
from finscope.infra.redis_client import RedisService
from finscope.services.auth import (
    REFRESH_COOKIE_NAME,
    AuthError,
    AuthService,
    brief_quota,
    CurrentUser,
)
from finscope.storage import InviteCodeRecord, SQLiteRepository, UserRecord


router = APIRouter(prefix="/auth", tags=["auth"])


def _client_ip(request: Request) -> str:
    forwarded = (request.headers.get("x-forwarded-for") or "").strip()
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"


def _set_refresh_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=token,
        max_age=max(86400, int(settings.refresh_token_ttl_days) * 86400),
        path="/api/v1/auth",
        httponly=True,
        secure=bool(settings.cookie_secure),
        samesite="lax",
    )


def _clear_refresh_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path="/api/v1/auth",
        httponly=True,
        secure=bool(settings.cookie_secure),
        samesite="lax",
    )


def _user_profile_dto(user: UserRecord | CurrentUser, settings: Settings) -> UserProfileDTO:
    return UserProfileDTO(
        brief_quota=brief_quota(user, cloud=settings.auth_required),
        user_id=user.user_id,
        email=user.email,
        display_name=user.display_name,
        role="admin" if user.role == "admin" else "user",
    )


def _invite_dto(invite: InviteCodeRecord) -> InviteCodeDTO:
    now = datetime.now()
    active = (
        invite.revoked_at is None
        and invite.used_count < invite.max_uses
        and (invite.expires_at is None or invite.expires_at >= now)
    )
    return InviteCodeDTO(
        code=invite.code,
        initial_brief_quota=invite.initial_brief_quota,
        max_uses=invite.max_uses,
        used_count=invite.used_count,
        note=invite.note,
        expires_at=invite.expires_at.isoformat() if invite.expires_at else None,
        revoked_at=invite.revoked_at.isoformat() if invite.revoked_at else None,
        created_at=invite.created_at.isoformat(),
        active=active,
    )


@router.get("/mode", response_model=ApiEnvelope[AuthModeDTO])
def auth_mode(
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[AuthModeDTO]:
    """Return whether authentication is enforced for this deployment."""

    return ApiEnvelope(
        data=AuthModeDTO(
            auth_required=bool(settings.auth_required),
            deployment_mode="cloud" if settings.auth_required else "local",
            default_trial_brief_quota=settings.default_trial_brief_quota,
            registration_mode="invite_only",
        )
    )


@router.post("/register", response_model=ApiEnvelope[AuthSessionDTO])
def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
    redis: RedisService = Depends(get_redis),
) -> ApiEnvelope[AuthSessionDTO]:
    ip = _client_ip(request)
    allowed, _ = redis.check_rate_limit(
        f"rl:auth:register:{ip}", max_requests=10, window_seconds=900,
    )
    if not allowed:
        raise AuthError("rate_limited", "注册请求过于频繁，请稍后再试。", status_code=429)

    service = AuthService(repository, settings)
    user, access_token, expires_in, raw_refresh = service.register_with_invite(
        email=payload.email,
        password=payload.password,
        display_name=payload.display_name,
        invite_code=payload.invite_code,
        user_agent=request.headers.get("user-agent", ""),
        ip_address=ip,
    )
    _set_refresh_cookie(response, raw_refresh, settings)
    return ApiEnvelope(
        data=AuthSessionDTO(
            access_token=access_token,
            expires_in=expires_in,
            user=_user_profile_dto(user, settings),
        )
    )


@router.post("/login", response_model=ApiEnvelope[AuthSessionDTO])
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
    redis: RedisService = Depends(get_redis),
) -> ApiEnvelope[AuthSessionDTO]:
    ip = _client_ip(request)
    allowed, _ = redis.check_rate_limit(
        f"rl:auth:login:{ip}", max_requests=20, window_seconds=300,
    )
    if not allowed:
        raise AuthError("rate_limited", "登录尝试过于频繁，请 5 分钟后再试。", status_code=429)

    service = AuthService(repository, settings)
    user, access_token, expires_in, raw_refresh = service.login(
        email=payload.email,
        password=payload.password,
        user_agent=request.headers.get("user-agent", ""),
        ip_address=ip,
    )
    _set_refresh_cookie(response, raw_refresh, settings)
    return ApiEnvelope(
        data=AuthSessionDTO(
            access_token=access_token,
            expires_in=expires_in,
            user=_user_profile_dto(user, settings),
        )
    )


@router.post("/refresh", response_model=ApiEnvelope[AuthSessionDTO])
def refresh_session(
    request: Request,
    response: Response,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[AuthSessionDTO]:
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    service = AuthService(repository, settings)
    user, access_token, expires_in, next_refresh = service.refresh_session(
        raw_refresh_token=raw_refresh,
        user_agent=request.headers.get("user-agent", ""),
        ip_address=_client_ip(request),
    )
    _set_refresh_cookie(response, next_refresh, settings)
    return ApiEnvelope(
        data=AuthSessionDTO(
            access_token=access_token,
            expires_in=expires_in,
            user=_user_profile_dto(user, settings),
        )
    )


@router.post("/logout", response_model=ApiEnvelope[LogoutDTO])
def logout(
    request: Request,
    response: Response,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[LogoutDTO]:
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    AuthService(repository, settings).logout(raw_refresh_token=raw_refresh)
    _clear_refresh_cookie(response, settings)
    return ApiEnvelope(data=LogoutDTO(logged_out=True))


@router.get("/me", response_model=ApiEnvelope[UserProfileDTO])
def get_me(
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[UserProfileDTO]:
    if settings.auth_required:
        user = get_repository(request).get_user_by_id(user.user_id)
        if user is None or not user.is_active:
            raise AuthError("account_disabled", "账号已停用。", status_code=403)
    return ApiEnvelope(data=_user_profile_dto(user, settings))


@router.get("/invites", response_model=ApiEnvelope[InviteCodeListDTO])
def list_invites(
    _: CurrentUser = Depends(require_admin),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[InviteCodeListDTO]:
    items = [_invite_dto(item) for item in repository.list_invite_codes()]
    return ApiEnvelope(data=InviteCodeListDTO(items=items))


@router.post("/invites", response_model=ApiEnvelope[InviteCodeDTO])
def create_invite(
    payload: InviteCreateRequest,
    admin: CurrentUser = Depends(require_admin),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[InviteCodeDTO]:
    record = AuthService(repository, settings).create_invite(
        created_by_user_id=admin.user_id,
        initial_brief_quota=payload.initial_brief_quota,
        max_uses=payload.max_uses,
        expires_days=payload.expires_days,
        note=payload.note,
    )
    return ApiEnvelope(data=_invite_dto(record))


@router.delete("/invites/{code}", response_model=ApiEnvelope[InviteRevokeDTO])
def revoke_invite(
    code: str,
    _: CurrentUser = Depends(require_admin),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[InviteRevokeDTO]:
    normalized = code.strip().upper()
    revoked = repository.revoke_invite_code(normalized)
    if not revoked:
        raise HTTPException(status_code=404)
    return ApiEnvelope(data=InviteRevokeDTO(code=normalized, revoked=True))


def _summary(user: UserRecord, settings: Settings) -> UserAdminSummaryDTO:
    return UserAdminSummaryDTO(
        **_user_profile_dto(user, settings).model_dump(),
        is_active=user.is_active, invited_by_code=user.invited_by_code,
        created_at=user.created_at.isoformat(),
        last_login_at=user.last_login_at.isoformat() if user.last_login_at else None,
    )


@router.get("/users", response_model=ApiEnvelope[UserListDTO])
def list_users(
    _: CurrentUser = Depends(require_admin),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[UserListDTO]:
    return ApiEnvelope(data=UserListDTO(items=[_summary(u, settings) for u in repository.list_users()]))


@router.post("/users/{user_id}/quota", response_model=ApiEnvelope[UserAdminSummaryDTO])
def adjust_quota(
    user_id: str,
    payload: UserQuotaAdjustRequest,
    admin: CurrentUser = Depends(require_admin),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[UserAdminSummaryDTO]:
    try:
        user = repository.adjust_user_brief_quota(
            user_id, actor_user_id=admin.user_id, **payload.model_dump(),
        )
    except KeyError as exc:
        raise HTTPException(status_code=404) from exc
    except ValueError as exc:
        raise AuthError(str(exc), "总额度不能低于已用和预扣次数之和。", status_code=422) from exc
    return ApiEnvelope(data=_summary(user, settings))
