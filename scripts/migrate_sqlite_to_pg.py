"""Idempotent one-shot migration tool from local SQLite to PostgreSQL 16.

Usage:
    FINSCOPE_DATABASE_URL=postgresql://finscope:...@localhost:5432/finscope \\
    .venv/Scripts/python scripts/migrate_sqlite_to_pg.py --sqlite data/finscope.db --owner-user-id <admin_user_id>
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sqlite3
import sys

import psycopg


# Ordered to satisfy foreign key constraints.
_SHARED_TABLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("securities", ("ts_code",)),
    ("security_directory", ("ts_code",)),
    ("sources", ("source_id",)),
    ("daily_bars", ("ts_code", "traded_at")),
    ("intraday_bars", ("ts_code", "period", "traded_at")),
    ("intraday_cache_status", ("ts_code", "period", "session_date")),
    ("sync_runs", ("run_id",)),
    ("financial_snapshots", ("ts_code",)),
    ("industry_profiles", ("ts_code",)),
    ("peer_industry_profiles", ("ts_code",)),
    ("valuation_snapshots", ("ts_code",)),
    ("risk_snapshots", ("ts_code",)),
    ("verified_events", ("event_id",)),
    ("verified_risk_penalties", ("ts_code", "code", "source_id")),
    ("source_statuses", ("ts_code", "domain", "provider", "endpoint")),
    ("research_scorecards", ("scorecard_id",)),
    ("stock_screener_snapshot", ("ts_code",)),
    ("hot_stocks", ("category", "rank")),
    ("market_ranking_status", ("status_id",)),
    ("market_ranking_items", ("ranking_type", "rank")),
    ("csi300_universe_status", ("status_id",)),
    ("csi300_constituents", ("ts_code",)),
    ("scheduled_scan_runs", ("run_id",)),
)


def _migrate_table(
    sq: sqlite3.Connection,
    pg: psycopg.Connection,
    table: str,
    conflict_cols: tuple[str, ...],
    *,
    extra_user_id: str | None = None,
    target_table: str | None = None,
) -> tuple[int, int]:
    dest = target_table or table
    exists = sq.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if exists is None:
        return 0, 0
    rows = sq.execute(f"SELECT * FROM {table}").fetchall()
    if not rows:
        return 0, 0
    cols = list(rows[0].keys())
    if extra_user_id is not None and "user_id" not in cols:
        cols = ["user_id", *cols]
        payload = [tuple([extra_user_id, *[row[c] for c in rows[0].keys()]]) for row in rows]
    else:
        payload = [tuple(row[c] for c in cols) for row in rows]

    col_list = ", ".join(cols)
    placeholders = ", ".join(["%s"] * len(cols))
    conflict_target = ", ".join(conflict_cols)
    non_pk = [c for c in cols if c not in conflict_cols]
    if non_pk:
        update_clause = ", ".join(f"{c} = EXCLUDED.{c}" for c in non_pk)
        stmt = (
            f"INSERT INTO {dest} ({col_list}) VALUES ({placeholders}) "
            f"ON CONFLICT ({conflict_target}) DO UPDATE SET {update_clause}"
        )
    else:
        stmt = (
            f"INSERT INTO {dest} ({col_list}) VALUES ({placeholders}) "
            f"ON CONFLICT ({conflict_target}) DO NOTHING"
        )
    with pg.cursor() as cur:
        cur.executemany(stmt, payload)
    pg.commit()
    pg_count = pg.execute(f"SELECT COUNT(*) FROM {dest}").fetchone()[0]
    return len(payload), int(pg_count)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Migrate FinScope SQLite cache to PostgreSQL 16.")
    parser.add_argument("--sqlite", default="data/finscope.db", help="Path to source SQLite DB")
    parser.add_argument(
        "--postgres-url",
        default=os.getenv("FINSCOPE_DATABASE_URL", ""),
        help="Target PostgreSQL DSN (defaults to FINSCOPE_DATABASE_URL)",
    )
    parser.add_argument(
        "--owner-user-id",
        default="local-owner",
        help="User ID that owns migrated watchlist/runs/notifications",
    )
    args = parser.parse_args(argv)

    sqlite_path = Path(args.sqlite)
    if not sqlite_path.is_file():
        print(f"SQLite database not found: {sqlite_path}", file=sys.stderr)
        return 2
    if not args.postgres_url.strip():
        print("Target PostgreSQL URL is required (--postgres-url or FINSCOPE_DATABASE_URL).", file=sys.stderr)
        return 2

    sq = sqlite3.connect(f"{sqlite_path.resolve().as_uri()}?mode=ro", uri=True)
    sq.row_factory = sqlite3.Row
    try:
        with psycopg.connect(args.postgres_url.strip()) as pg:
            for table, pk in _SHARED_TABLES:
                src_n, dst_n = _migrate_table(sq, pg, table, pk)
                if src_n > 0:
                    print(f"[shared] {table}: migrated {src_n} rows (pg total={dst_n})")

            for src_t, dst_t, pk in (
                ("watchlist", "user_watchlists", ("user_id", "ts_code")),
                ("research_runs", "research_runs", ("run_id",)),
                ("research_jobs", "research_jobs", ("job_id",)),
                ("notifications", "notifications", ("notification_id",)),
            ):
                src_n, dst_n = _migrate_table(
                    sq, pg, src_t, pk, extra_user_id=args.owner_user_id, target_table=dst_t,
                )
                if src_n > 0:
                    print(f"[user={args.owner_user_id}] {src_t} -> {dst_t}: migrated {src_n} rows (pg total={dst_n})")
    finally:
        sq.close()
    print("Migration completed successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
