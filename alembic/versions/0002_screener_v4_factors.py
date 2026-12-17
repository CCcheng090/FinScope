"""Add materialized v4 extra factors and 3-strategy cached scores to stock_screener_snapshot.

Revision ID: 0002_screener_v4_factors
Revises: 0001_initial_postgres
Create Date: 2026-12-17
"""

from __future__ import annotations

from alembic import op


revision = "0002_screener_v4_factors"
down_revision = "0001_initial_postgres"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for col_ddl in (
        "liquidity_position_score DOUBLE PRECISION",
        "risk_lowvol_score DOUBLE PRECISION",
        "momentum_score DOUBLE PRECISION",
        "momentum_rating TEXT",
        "momentum_coverage DOUBLE PRECISION",
        "balanced_score DOUBLE PRECISION",
        "balanced_rating TEXT",
        "balanced_coverage DOUBLE PRECISION",
        "value_score DOUBLE PRECISION",
        "value_rating TEXT",
        "value_coverage DOUBLE PRECISION",
    ):
        op.execute(f"ALTER TABLE stock_screener_snapshot ADD COLUMN IF NOT EXISTS {col_ddl}")
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_screener_momentum_score ON stock_screener_snapshot(momentum_score DESC, ts_code ASC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_screener_balanced_score ON stock_screener_snapshot(balanced_score DESC, ts_code ASC)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_screener_value_score ON stock_screener_snapshot(value_score DESC, ts_code ASC)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS idx_screener_value_score")
    op.execute("DROP INDEX IF EXISTS idx_screener_balanced_score")
    op.execute("DROP INDEX IF EXISTS idx_screener_momentum_score")
    for col in (
        "value_coverage",
        "value_rating",
        "value_score",
        "balanced_coverage",
        "balanced_rating",
        "balanced_score",
        "momentum_coverage",
        "momentum_rating",
        "momentum_score",
        "risk_lowvol_score",
        "liquidity_position_score",
    ):
        op.execute(f"ALTER TABLE stock_screener_snapshot DROP COLUMN IF EXISTS {col}")
