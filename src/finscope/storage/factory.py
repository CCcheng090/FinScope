"""Repository factory selecting local SQLite or production PostgreSQL from Settings."""

from __future__ import annotations

from finscope.config import Settings
from finscope.storage.db_adapter import PostgresAdapter
from finscope.storage.sqlite import SQLiteRepository


def create_repository(settings: Settings, *, read_only: bool = False) -> SQLiteRepository:
    """Instantiate the unified repository backed by PostgreSQL (if configured) or SQLite."""

    if settings.uses_postgres and settings.database_url:
        adapter = PostgresAdapter(settings.database_url, read_only=read_only)
        return SQLiteRepository(
            settings.database_path,
            read_only=read_only,
            db_adapter=adapter,
        )
    return SQLiteRepository(settings.database_path, read_only=read_only)
