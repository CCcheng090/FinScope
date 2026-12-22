"""Track trial grants, reservations and settlements."""

from alembic import op

revision = "0003_cloud_quota_and_dual_mode"
down_revision = "0002_screener_v4_factors"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users ADD COLUMN brief_quota_total INTEGER NOT NULL DEFAULT 5 CHECK (brief_quota_total >= 0)")
    op.execute("ALTER TABLE users ADD COLUMN brief_quota_used INTEGER NOT NULL DEFAULT 0 CHECK (brief_quota_used >= 0)")
    op.execute("ALTER TABLE users ADD COLUMN brief_quota_reserved INTEGER NOT NULL DEFAULT 0 CHECK (brief_quota_reserved >= 0)")
    op.execute("ALTER TABLE invite_codes ADD COLUMN initial_brief_quota INTEGER CHECK (initial_brief_quota IS NULL OR initial_brief_quota >= 0)")
    op.execute("ALTER TABLE research_jobs ADD COLUMN quota_state TEXT NOT NULL DEFAULT 'none' CHECK (quota_state IN ('none', 'reserved', 'consumed', 'refunded'))")
    op.execute("""
        CREATE TABLE IF NOT EXISTS brief_quota_ledger (
            entry_id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            delta INTEGER NOT NULL,
            reason TEXT NOT NULL CHECK (reason IN ('initial_trial', 'reserve', 'consume', 'refund', 'admin_adjust')),
            reference_id TEXT,
            note TEXT NOT NULL DEFAULT '',
            actor_user_id TEXT,
            created_at TEXT NOT NULL
        )
    """)
    op.execute("CREATE INDEX IF NOT EXISTS idx_brief_quota_ledger_user_created ON brief_quota_ledger(user_id, created_at DESC)")


def downgrade() -> None:
    op.execute("DROP TABLE brief_quota_ledger")
    op.execute("ALTER TABLE users DROP COLUMN brief_quota_total")
    op.execute("ALTER TABLE users DROP COLUMN brief_quota_used")
    op.execute("ALTER TABLE users DROP COLUMN brief_quota_reserved")
    op.execute("ALTER TABLE invite_codes DROP COLUMN initial_brief_quota")
    op.execute("ALTER TABLE research_jobs DROP COLUMN quota_state")
