"""Database dialect adapter supporting local SQLite and production PostgreSQL 16.

The adapter lets FinScope run one unified SQL repository across both:
- Local single-user SQLite (zero external setup, instant unit tests).
- Production multi-worker PostgreSQL 16 via ``psycopg_pool.ConnectionPool``.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Any, Protocol


def translate_qmark_to_pyformat(sql: str) -> str:
    """Convert SQLite ``?`` parameter placeholders to PostgreSQL ``%s``.

    Carefully preserves single-quoted string literals, double-quoted identifiers,
    line comments (``-- ...``), and block comments (``/* ... */``), while escaping
    literal ``%`` characters inside SQL (e.g., ``LIKE '%foo%'`` -> ``'%%foo%%'``).
    """

    out: list[str] = []
    i = 0
    n = len(sql)
    in_single = False
    in_double = False
    in_line_comment = False
    in_block_comment = False

    while i < n:
        ch = sql[i]
        nxt = sql[i + 1] if i + 1 < n else ""

        if in_line_comment:
            out.append("%%" if ch == "%" else ch)
            if ch == "\n":
                in_line_comment = False
            i += 1
            continue

        if in_block_comment:
            if ch == "*" and nxt == "/":
                out.append("*/")
                in_block_comment = False
                i += 2
            else:
                out.append("%%" if ch == "%" else ch)
                i += 1
            continue

        if in_single:
            if ch == "'" and nxt == "'":
                out.append("''")
                i += 2
                continue
            if ch == "'":
                in_single = False
                out.append("'")
            else:
                out.append("%%" if ch == "%" else ch)
            i += 1
            continue

        if in_double:
            if ch == '"' and nxt == '"':
                out.append('""')
                i += 2
                continue
            if ch == '"':
                in_double = False
                out.append('"')
            else:
                out.append("%%" if ch == "%" else ch)
            i += 1
            continue

        if ch == "-" and nxt == "-":
            in_line_comment = True
            out.append("--")
            i += 2
            continue
        if ch == "/" and nxt == "*":
            in_block_comment = True
            out.append("/*")
            i += 2
            continue
        if ch == "'":
            in_single = True
            out.append("'")
            i += 1
            continue
        if ch == '"':
            in_double = True
            out.append('"')
            i += 1
            continue
        if ch == "?":
            out.append("%s")
            i += 1
            continue
        if ch == "%":
            out.append("%%")
            i += 1
            continue
        out.append(ch)
        i += 1

    return "".join(out)


class DatabaseAdapter(Protocol):
    dialect: str
    read_only: bool

    @contextmanager
    def connection(self) -> Iterator[Any]: ...

    def close(self) -> None: ...


class SQLiteAdapter:
    """Thin wrapper around stdlib ``sqlite3`` preserving existing FinScope semantics."""

    dialect = "sqlite"

    def __init__(self, database_path: str | Path, *, read_only: bool = False) -> None:
        self.database_path = Path(database_path)
        self.read_only = read_only
        self._memory_connection: sqlite3.Connection | None = None
        if self.read_only and str(database_path) == ":memory:":
            raise ValueError("an in-memory SQLite repository cannot be read-only")
        if str(database_path) == ":memory:":
            self._memory_connection = sqlite3.connect(":memory:")
            self._memory_connection.row_factory = sqlite3.Row
            self._memory_connection.execute("PRAGMA foreign_keys = ON")
        if self.database_path != Path(":memory:") and not self.read_only:
            self.database_path.parent.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        if self._memory_connection is not None:
            return self._memory_connection
        if self.read_only:
            conn = sqlite3.connect(
                f"{self.database_path.resolve().as_uri()}?mode=ro",
                uri=True,
                timeout=30,
            )
        else:
            conn = sqlite3.connect(self.database_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 30000")
        if not self.read_only:
            conn.execute("PRAGMA synchronous = NORMAL")
        return conn

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        if self._memory_connection is not None:
            yield self._memory_connection
            return
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()

    def close(self) -> None:
        if self._memory_connection is not None:
            self._memory_connection.close()
            self._memory_connection = None


class _PostgresConnectionProxy:
    """Expose a ``sqlite3.Connection``-compatible surface over a ``psycopg`` connection."""

    def __init__(self, raw_conn: Any, *, read_only: bool = False) -> None:
        self._conn = raw_conn
        self._read_only = read_only

    def execute(self, sql: str, params: Sequence[Any] | tuple[Any, ...] = ()):
        stripped = sql.strip().upper()
        if stripped in {"BEGIN IMMEDIATE", "BEGIN EXCLUSIVE", "BEGIN DEFERRED"}:
            return self._conn.cursor()
        pg_sql = translate_qmark_to_pyformat(sql)
        cur = self._conn.cursor()
        if params:
            cur.execute(pg_sql, params)
        else:
            cur.execute(pg_sql)
        return cur

    def executemany(self, sql: str, seq_of_params: Iterable[Sequence[Any]]):
        pg_sql = translate_qmark_to_pyformat(sql)
        cur = self._conn.cursor()
        cur.executemany(pg_sql, list(seq_of_params))
        return cur

    def commit(self) -> None:
        if not self._read_only:
            self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()


class PostgresAdapter:
    """Pooled PostgreSQL 16 adapter using ``psycopg`` v3 and ``dict_row``."""

    dialect = "postgresql"

    def __init__(
        self,
        dsn: str,
        *,
        read_only: bool = False,
        min_size: int = 2,
        max_size: int = 20,
    ) -> None:
        if not dsn or not dsn.strip():
            raise ValueError("PostgreSQL DSN must not be empty")
        self.dsn = dsn.strip()
        self.read_only = read_only
        self._min_size = min_size
        self._max_size = max_size
        self._pool: Any | None = None

    def _ensure_pool(self) -> Any:
        if self._pool is None:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            self._pool = ConnectionPool(
                conninfo=self.dsn,
                min_size=self._min_size,
                max_size=self._max_size,
                kwargs={"row_factory": dict_row},
                open=True,
            )
        return self._pool

    @contextmanager
    def connection(self) -> Iterator[_PostgresConnectionProxy]:
        pool = self._ensure_pool()
        with pool.connection() as raw_conn:
            if self.read_only:
                raw_conn.execute("SET TRANSACTION READ ONLY")
            proxy = _PostgresConnectionProxy(raw_conn, read_only=self.read_only)
            try:
                yield proxy
                if self.read_only:
                    raw_conn.rollback()
            except Exception:
                raw_conn.rollback()
                raise

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None
