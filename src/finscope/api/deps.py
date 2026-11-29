"""Dependency accessors that expose only local, injected application state."""

from __future__ import annotations

from typing import cast

from fastapi import HTTPException, Request

from finscope.config import Settings
from finscope.storage import SQLiteRepository


def get_settings(request: Request) -> Settings:
    """Return the settings explicitly bound to this FastAPI application."""

    return cast(Settings, request.app.state.settings)


def get_repository(request: Request) -> SQLiteRepository:
    """Return an injected repository or a cache-only default repository.

    Application import and factory creation intentionally avoid opening SQLite.
    GET and HEAD requests may only open an existing cache in SQLite read-only
    mode, so browser navigation cannot bootstrap a database or apply schema
    changes. Explicit non-GET workflows retain the writable bootstrap path.
    This dependency never constructs a provider, scheduler, or LLM client.
    """

    repository = getattr(request.app.state, "repository", None)
    if repository is not None:
        return cast(SQLiteRepository, repository)

    database_path = get_settings(request).database_path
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
