"""Application factory for the side-effect-free FinScope HTTP API."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from finscope.api.routers.actions import router as actions_router
from finscope.api.routers.auth import router as auth_router
from finscope.api.routers.notifications import router as notifications_router
from finscope.api.routers.operations import router as operations_router
from finscope.api.routers.overview import router as overview_router
from finscope.api.routers.research import router as research_router
from finscope.api.routers.stocks import router as stocks_router
from finscope.api.schemas.common import ApiEnvelope, ApiError
from finscope.config import Settings
from finscope.infra.redis_client import RedisService
from finscope.services.auth import AuthError
from finscope.storage import SQLiteRepository, create_repository


API_PREFIX = "/api/v1"
VITE_LOCAL_ORIGINS = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)


class _NoStoreASGIMiddleware:
    """Set a cache-safe response header even for outer CORS preflight replies."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_no_store(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", ()))
                if not any(key.lower() == b"cache-control" for key, _ in headers):
                    headers.append((b"cache-control", b"no-store"))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_no_store)


class _CorsProtectedFastAPI(FastAPI):
    """Place CORS outside ServerErrorMiddleware for safe 500 responses too."""

    def __init__(self, *args, allowed_origins: tuple[str, ...] = VITE_LOCAL_ORIGINS, **kwargs) -> None:
        self._allowed_origins = list(allowed_origins)
        super().__init__(*args, **kwargs)

    def build_middleware_stack(self) -> ASGIApp:
        inner_stack = super().build_middleware_stack()
        return _NoStoreASGIMiddleware(
            CORSMiddleware(
                inner_stack,
                allow_origins=self._allowed_origins,
                allow_credentials=True,
                allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
                allow_headers=["Content-Type", "Authorization"],
            )
        )


def _error_response(status_code: int, *, code: str, message: str) -> JSONResponse:
    envelope = ApiEnvelope(error=ApiError(code=code, message=message))
    # ServerErrorMiddleware handles an unhandled route exception outside custom
    # HTTP middleware, so errors must carry this header themselves as well.
    return JSONResponse(
        status_code=status_code,
        content=envelope.model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )


def _resolve_static_dir(static_dir: Path | None) -> Path | None:
    if static_dir is not None:
        candidate = Path(static_dir)
    else:
        raw = os.getenv("FINSCOPE_STATIC_DIR", "").strip()
        if not raw:
            return None
        candidate = Path(raw)
    resolved = candidate.resolve()
    if (resolved / "index.html").is_file():
        return resolved
    return None


def _mount_spa_static(app: FastAPI, static_root: Path) -> None:
    index_html = static_root / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        normalized = full_path.lstrip("/")
        if normalized == "api" or normalized.startswith("api/"):
            raise StarletteHTTPException(status_code=404)
        if normalized:
            candidate = (static_root / normalized).resolve()
            if candidate.is_relative_to(static_root) and candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(index_html)


def create_app(
    settings: Settings | None = None,
    repository: SQLiteRepository | None = None,
    static_dir: Path | None = None,
) -> FastAPI:
    """Create an API app with injected local configuration and repository only.

    Construction intentionally avoids provider and LLM factories.  Browser GET
    requests only use the injected SQLite repository; write/refresh workflows
    are exposed as explicit POST endpoints.  When ``static_dir`` (or
    ``FINSCOPE_STATIC_DIR``) points to a built React ``dist`` directory, GET
    requests outside ``/api`` serve static assets with SPA ``index.html``
    fallback.
    """

    resolved_settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        if repository is None and (
            resolved_settings.uses_postgres or resolved_settings.database_path.is_file()
        ):
            try:
                from finscope.services.runtime_settings import resolve_effective_settings

                boot_repo = create_repository(resolved_settings, read_only=True)
                effective, _, _ = resolve_effective_settings(resolved_settings, boot_repo)
                fastapi_app.state.settings = effective
            except Exception:
                pass
        if (
            resolved_settings.auto_warmup
            and repository is None
            and resolved_settings.task_backend != "celery"
        ):
            from finscope.services.fast_market_sync import WarmupCoordinator

            def _writable_repo() -> SQLiteRepository:
                existing = getattr(fastapi_app.state, "repository", None)
                if existing is None:
                    existing = create_repository(resolved_settings, read_only=False)
                    fastapi_app.state.repository = existing
                return existing

            coordinator = WarmupCoordinator(
                repository_factory=_writable_repo,
                settings=fastapi_app.state.settings,
            )
            fastapi_app.state.warmup_coordinator = coordinator
            coordinator.trigger_if_needed()
        yield

    app = _CorsProtectedFastAPI(
        title="FinScope API",
        version=resolved_settings.app_version,
        lifespan=lifespan,
        allowed_origins=resolved_settings.allowed_origins or VITE_LOCAL_ORIGINS,
    )
    app.state.base_env_settings = resolved_settings
    app.state.settings = resolved_settings
    app.state.repository = repository
    app.state.redis_service = RedisService(resolved_settings.redis_url)

    @app.middleware("http")
    async def prevent_http_caching(
        request: Request,
        call_next: RequestResponseEndpoint,
    ):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(AuthError)
    async def auth_error(_: Request, exc: AuthError) -> JSONResponse:
        return _error_response(exc.status_code, code=exc.code, message=exc.message)

    @app.exception_handler(RequestValidationError)
    async def request_validation_error(_: Request, __: RequestValidationError) -> JSONResponse:
        return _error_response(422, code="invalid_request", message="请求参数无效")

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        if exc.status_code == 404:
            return _error_response(404, code="not_found", message="请求的资源不存在")
        if exc.status_code == 503:
            return _error_response(503, code="cache_unavailable", message="本地缓存尚未初始化")
        return _error_response(exc.status_code, code="request_rejected", message="请求未被接受")

    @app.exception_handler(Exception)
    async def unexpected_error(_: Request, __: Exception) -> JSONResponse:
        return _error_response(500, code="internal_error", message="服务暂时不可用")

    app.include_router(auth_router, prefix=API_PREFIX)
    app.include_router(operations_router, prefix=API_PREFIX)
    app.include_router(actions_router, prefix=API_PREFIX)
    app.include_router(overview_router, prefix=API_PREFIX)
    app.include_router(stocks_router, prefix=API_PREFIX)
    app.include_router(research_router, prefix=API_PREFIX)
    app.include_router(notifications_router, prefix=API_PREFIX)

    resolved_static_dir = _resolve_static_dir(static_dir)
    if resolved_static_dir is not None:
        _mount_spa_static(app, resolved_static_dir)
    return app
