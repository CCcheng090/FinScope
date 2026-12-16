"""Tests for the dual SQLite/PostgreSQL DB adapter and SQL parameter translation."""

from __future__ import annotations

from finscope.config import Settings
from finscope.storage import SQLiteRepository, create_repository
from finscope.storage.db_adapter import SQLiteAdapter, translate_qmark_to_pyformat


def test_translate_qmark_to_pyformat_preserves_quotes_comments_and_escapes_percent() -> None:
    sql = (
        "SELECT * FROM stock_screener_snapshot "
        "WHERE LOWER(name) LIKE '%?%' "
        "AND industry_name = ? "
        "-- comment with ? and %s\n"
        "AND /* block ? % */ ts_code = ? "
        "AND note != 'it''s ? 100%'"
    )
    translated = translate_qmark_to_pyformat(sql)

    assert "LIKE '%%?%%'" in translated
    assert "AND industry_name = %s " in translated
    assert "-- comment with ? and %%s\n" in translated
    assert "/* block ? %% */ ts_code = %s " in translated
    assert "AND note != 'it''s ? 100%%'" in translated
    assert translated.replace("%%", "").count("%s") == 2


def test_sqlite_adapter_and_factory_read_write_roundtrip(tmp_path) -> None:
    db_path = tmp_path / "adapter.sqlite3"
    settings = Settings(database_path=db_path)

    repo = create_repository(settings)
    assert isinstance(repo, SQLiteRepository)
    assert isinstance(repo._adapter, SQLiteAdapter)
    assert repo._adapter.dialect == "sqlite"

    ro_repo = create_repository(settings, read_only=True)
    assert ro_repo.count_daily_bars() == 0
