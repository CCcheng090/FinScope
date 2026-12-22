"""Dependency accessors that expose only local, injected application state."""

from __future__ import annotations

from typing import cast

from fastapi import Depends, HTTPException, Request

from finscope.config import Settings
from finscope.infra.redis_client import RedisService
from finscope.services.auth import (
    AuthError,
    CurrentUser,
    LOCAL_OWNER_USER,
    decode_access_token,
)
from finscope.storage import SQLiteRepository, create_repository


def get_settings(request: Request) -> Settings:
    """Return the settings explicitly bound to this FastAPI application."""

    return cast(Settings, request.app.state.settings)


def get_redis(request: Request) -> RedisService:
    """Return the RedisService bound to this app (or an in-process fallback)."""

    service = getattr(request.app.state, "redis_service", None)
    if service is None:
        settings = get_settings(request)
        service = RedisService(settings.redis_url)
        request.app.state.redis_service = service
    return cast(RedisService, service)


def get_repository(request: Request) -> SQLiteRepository:
    """Return an injected repository or a cache-only default repository.

    Application import and factory creation intentionally avoid opening SQLite.
    GET and HEAD requests may only open an existing cache in read-only mode,
    so browser navigation cannot bootstrap a database or apply schema changes.
    Explicit non-GET workflows retain the writable bootstrap path.
    This dependency never constructs a provider, scheduler, or LLM client.
    """

    repository = getattr(request.app.state, "repository", None)
    if repository is not None:
        return cast(SQLiteRepository, repository)

    settings = get_settings(request)
    if settings.uses_postgres:
        if request.method in {"GET", "HEAD"}:
            repository = getattr(request.app.state, "read_repository", None)
            if repository is None:
                repository = create_repository(settings, read_only=True)
                request.app.state.read_repository = repository
            return cast(SQLiteRepository, repository)
        repository = create_repository(settings, read_only=False)
        request.app.state.repository = repository
        return cast(SQLiteRepository, repository)

    database_path = settings.database_path
    if request.method in {"GET", "HEAD"}:
        repository = getattr(request.app.state, "read_repository", None)
        if repository is None:
            if not database_path.is_file():
                raise HTTPException(status_code=503)
            repository = SQLiteRepository(database_path, read_only=True)
            request.app.state.read_repository = repository
        return cast(SQLiteRepository, repository)

    repository = SQLiteRepository(database_path)
    request.app.state.repository = repository
    return cast(SQLiteRepository, repository)


def get_current_user(request: Request) -> CurrentUser:
    """Resolve the current authenticated principal.

    In local single-user mode (``auth_required=False``), returns the built-in
    ``LOCAL_OWNER_USER`` admin principal without requiring any headers so local
    development and desktop usage remain frictionless.
    """

    settings = get_settings(request)
    if not settings.auth_required:
        return LOCAL_OWNER_USER

    auth_header = (request.headers.get("authorization") or "").strip()
    if not auth_header.lower().startswith("bearer "):
        raise AuthError("auth_required", "请先登录后再访问。", status_code=401)
    token = auth_header[7:].strip()
    if not token:
        raise AuthError("auth_required", "请先登录后再访问。", status_code=401)
    claims = decode_access_token(token, settings=settings)
    account = get_repository(request).get_user_by_id(claims.user_id)
    if account is None or not account.is_active:
        raise AuthError("account_disabled", "当前账号不可用。", status_code=403)
    return CurrentUser(
        user_id=account.user_id, role=account.role,
        email=account.email, display_name=account.display_name,
    )


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """Require an administrator principal for system-wide operations."""

    if not user.is_admin:
        raise AuthError("admin_required", "该操作仅限管理员执行。", status_code=403)
    return user
