"""Initial FinScope PostgreSQL 16 schema (shared market cache + multi-tenant auth & BYOK).

Revision ID: 0001_initial_postgres
Revises:
Create Date: 2026-12-16
"""

from __future__ import annotations

from alembic import op

revision = "0001_initial_postgres"
down_revision = None
branch_labels = None
depends_on = None


_SCHEMA_STATEMENTS: tuple[str, ...] = (
    # ---- Multi-tenant authentication & invite-only beta tables ----
    """
    CREATE TABLE IF NOT EXISTS users (
        user_id TEXT PRIMARY KEY,
        email TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
        is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
        invited_by_code TEXT,
        created_at TEXT NOT NULL,
        last_login_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS invite_codes (
        code TEXT PRIMARY KEY,
        created_by_user_id TEXT NOT NULL,
        max_uses INTEGER NOT NULL DEFAULT 1 CHECK (max_uses >= 1),
        used_count INTEGER NOT NULL DEFAULT 0 CHECK (used_count >= 0 AND used_count <= max_uses),
        note TEXT NOT NULL DEFAULT '',
        expires_at TEXT,
        revoked_at TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS user_sessions (
        session_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
        refresh_token_hash TEXT NOT NULL UNIQUE,
        user_agent TEXT NOT NULL DEFAULT '',
        ip_address TEXT NOT NULL DEFAULT '',
        expires_at TEXT NOT NULL,
        revoked_at TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS user_watchlists (
        user_id TEXT NOT NULL,
        ts_code TEXT NOT NULL,
        name TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
        added_at TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (user_id, ts_code)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS user_settings (
        user_id TEXT NOT NULL,
        setting_key TEXT NOT NULL,
        setting_value TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (user_id, setting_key)
    )
    """,
    # ---- Global shared A-share market & evidence cache ----
    """
    CREATE TABLE IF NOT EXISTS securities (
        ts_code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS security_directory (
        ts_code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        exchange TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sources (
        source_id TEXT PRIMARY KEY,
        source_type TEXT NOT NULL,
        title TEXT NOT NULL,
        published_at TEXT NOT NULL,
        url TEXT,
        excerpt TEXT NOT NULL DEFAULT '',
        stored_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS daily_bars (
        ts_code TEXT NOT NULL REFERENCES securities(ts_code),
        traded_at TEXT NOT NULL,
        open DOUBLE PRECISION NOT NULL,
        high DOUBLE PRECISION NOT NULL,
        low DOUBLE PRECISION NOT NULL,
        close DOUBLE PRECISION NOT NULL,
        volume DOUBLE PRECISION NOT NULL,
        source_id TEXT NOT NULL REFERENCES sources(source_id),
        PRIMARY KEY (ts_code, traded_at)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS intraday_bars (
        ts_code TEXT NOT NULL REFERENCES securities(ts_code),
        period TEXT NOT NULL CHECK (period IN ('1', '5', '15', '30', '60')),
        traded_at TEXT NOT NULL,
        open DOUBLE PRECISION NOT NULL,
        high DOUBLE PRECISION NOT NULL,
        low DOUBLE PRECISION NOT NULL,
        close DOUBLE PRECISION NOT NULL,
        volume DOUBLE PRECISION NOT NULL,
        source_id TEXT NOT NULL REFERENCES sources(source_id),
        PRIMARY KEY (ts_code, period, traded_at)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS intraday_cache_status (
        ts_code TEXT NOT NULL,
        period TEXT NOT NULL CHECK (period IN ('1', '5', '15', '30', '60')),
        session_date TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('available', 'unavailable')),
        checked_at TEXT NOT NULL,
        as_of TEXT,
        error_code TEXT,
        PRIMARY KEY (ts_code, period, session_date)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sync_runs (
        run_id TEXT PRIMARY KEY,
        status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
        started_at TEXT NOT NULL,
        completed_at TEXT,
        symbols_json TEXT NOT NULL,
        start_date TEXT,
        end_date TEXT,
        provider_name TEXT NOT NULL,
        error_code TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS watchlist (
        ts_code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
        added_at TEXT NOT NULL,
        notes TEXT NOT NULL DEFAULT ''
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS signal_events (
        event_id TEXT PRIMARY KEY,
        ts_code TEXT NOT NULL,
        name TEXT NOT NULL,
        event_type TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        detected_at TEXT NOT NULL,
        trigger_reason TEXT NOT NULL,
        trigger_value DOUBLE PRECISION,
        source_ids_json TEXT NOT NULL,
        metadata_json TEXT NOT NULL DEFAULT '{}',
        origin TEXT NOT NULL DEFAULT 'legacy'
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS signal_rule_config (
        config_id INTEGER PRIMARY KEY CHECK (config_id = 1),
        config_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS financial_snapshots (
        ts_code TEXT PRIMARY KEY,
        snapshot_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS industry_profiles (
        ts_code TEXT PRIMARY KEY,
        profile_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS peer_industry_profiles (
        ts_code TEXT PRIMARY KEY,
        profile_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS research_scorecards (
        scorecard_id TEXT PRIMARY KEY,
        ts_code TEXT NOT NULL,
        as_of TEXT NOT NULL,
        style TEXT NOT NULL,
        scorecard_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(ts_code, as_of, style)
    )
    """,
    # ---- User-scoped private business tables ----
    """
    CREATE TABLE IF NOT EXISTS research_runs (
        run_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'local-owner',
        ts_code TEXT NOT NULL,
        scorecard_id TEXT,
        model_name TEXT NOT NULL,
        prompt_version TEXT NOT NULL,
        brief_json TEXT NOT NULL,
        input_snapshot_json TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS notifications (
        notification_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'local-owner',
        ts_code TEXT NOT NULL,
        category TEXT NOT NULL,
        title TEXT NOT NULL,
        body TEXT NOT NULL,
        created_at TEXT NOT NULL,
        read_at TEXT,
        dedupe_key TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS scheduled_scan_runs (
        run_id TEXT PRIMARY KEY,
        scope TEXT NOT NULL,
        style TEXT NOT NULL,
        trading_date TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('running', 'succeeded', 'skipped', 'failed')),
        started_at TEXT NOT NULL,
        completed_at TEXT,
        scanned_count INTEGER NOT NULL DEFAULT 0 CHECK (scanned_count >= 0),
        candidate_count INTEGER NOT NULL DEFAULT 0 CHECK (candidate_count >= 0),
        notification_count INTEGER NOT NULL DEFAULT 0 CHECK (notification_count >= 0),
        attempt_count INTEGER NOT NULL DEFAULT 1 CHECK (attempt_count >= 1),
        error_code TEXT,
        UNIQUE(scope, style, trading_date)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS valuation_snapshots (
        ts_code TEXT PRIMARY KEY,
        snapshot_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS source_statuses (
        ts_code TEXT NOT NULL,
        domain TEXT NOT NULL,
        provider TEXT NOT NULL,
        endpoint TEXT NOT NULL,
        status_json TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (ts_code, domain, provider, endpoint)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS verified_events (
        event_id TEXT PRIMARY KEY,
        ts_code TEXT NOT NULL,
        kind TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        source_id TEXT NOT NULL,
        event_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS risk_snapshots (
        ts_code TEXT PRIMARY KEY,
        snapshot_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS verified_risk_penalties (
        ts_code TEXT NOT NULL,
        code TEXT NOT NULL,
        source_id TEXT NOT NULL,
        penalty_json TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (ts_code, code, source_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS market_ranking_status (
        status_id INTEGER PRIMARY KEY CHECK (status_id = 1),
        source TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('available', 'unavailable')),
        checked_at TEXT NOT NULL,
        error_code TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS market_ranking_items (
        ranking_type TEXT NOT NULL CHECK (ranking_type IN ('gainers', 'losers', 'volume', 'amount')),
        rank INTEGER NOT NULL CHECK (rank >= 1 AND rank <= 10),
        ts_code TEXT NOT NULL,
        name TEXT NOT NULL,
        latest_price DOUBLE PRECISION NOT NULL,
        change_percent DOUBLE PRECISION NOT NULL,
        volume DOUBLE PRECISION NOT NULL,
        amount DOUBLE PRECISION NOT NULL,
        as_of TEXT NOT NULL,
        refreshed_at TEXT NOT NULL,
        industry_name TEXT,
        industry_source TEXT,
        industry_checked_at TEXT,
        PRIMARY KEY (ranking_type, rank)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS csi300_universe_status (
        status_id INTEGER PRIMARY KEY CHECK (status_id = 1),
        status TEXT NOT NULL CHECK (status IN ('available', 'unavailable')),
        checked_at TEXT NOT NULL,
        as_of TEXT,
        source_id TEXT REFERENCES sources(source_id),
        error_code TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS csi300_constituents (
        ts_code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        as_of TEXT NOT NULL,
        source_id TEXT NOT NULL REFERENCES sources(source_id),
        synced_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS csi300_cache_refresh_runs (
        run_id TEXT PRIMARY KEY,
        universe_source_id TEXT NOT NULL CHECK (length(universe_source_id) > 0),
        universe_snapshot_hash TEXT NOT NULL CHECK (length(universe_snapshot_hash) > 0),
        member_count INTEGER NOT NULL CHECK (member_count = 300),
        total_count INTEGER NOT NULL DEFAULT 300 CHECK (total_count = 300),
        status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'partial', 'completed', 'failed', 'stopped')),
        succeeded_count INTEGER NOT NULL DEFAULT 0 CHECK (succeeded_count >= 0),
        partial_count INTEGER NOT NULL DEFAULT 0 CHECK (partial_count >= 0),
        failed_count INTEGER NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
        skipped_count INTEGER NOT NULL DEFAULT 0 CHECK (skipped_count >= 0),
        created_at TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT,
        updated_at TEXT NOT NULL,
        lease_owner TEXT,
        lease_expires_at TEXT,
        error_code TEXT CHECK (error_code IS NULL OR error_code ~ '^[a-z0-9_]{1,80}$'),
        CHECK (succeeded_count + partial_count + failed_count + skipped_count <= member_count)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS csi300_cache_refresh_items (
        run_id TEXT NOT NULL REFERENCES csi300_cache_refresh_runs(run_id) ON DELETE CASCADE,
        ts_code TEXT NOT NULL CHECK (ts_code ~ '^[0-9]{6}\\.(SZ|SH|BJ)$'),
        name TEXT NOT NULL CHECK (length(name) > 0),
        status TEXT NOT NULL CHECK (status IN ('pending', 'running', 'succeeded', 'partial', 'failed', 'skipped')),
        attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
        daily_state TEXT NOT NULL DEFAULT 'pending',
        financial_state TEXT NOT NULL DEFAULT 'pending',
        industry_state TEXT NOT NULL DEFAULT 'pending',
        valuation_state TEXT NOT NULL DEFAULT 'pending',
        risk_state TEXT NOT NULL DEFAULT 'pending',
        scorecard_recalculated INTEGER NOT NULL DEFAULT 0 CHECK (scorecard_recalculated IN (0, 1)),
        error_code TEXT CHECK (error_code IS NULL OR error_code ~ '^[a-z0-9_]{1,80}$'),
        started_at TEXT,
        completed_at TEXT,
        updated_at TEXT NOT NULL,
        lease_owner TEXT,
        lease_expires_at TEXT,
        PRIMARY KEY (run_id, ts_code)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS stock_screener_snapshot (
        ts_code TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        industry_name TEXT,
        latest_price DOUBLE PRECISION,
        change_percent DOUBLE PRECISION,
        turnover_rate DOUBLE PRECISION,
        volume DOUBLE PRECISION,
        amount DOUBLE PRECISION,
        pe_ttm DOUBLE PRECISION,
        pb DOUBLE PRECISION,
        hot_rank INTEGER,
        is_csi300 INTEGER NOT NULL DEFAULT 0 CHECK (is_csi300 IN (0, 1)),
        in_watchlist INTEGER NOT NULL DEFAULT 0 CHECK (in_watchlist IN (0, 1)),
        score DOUBLE PRECISION,
        rating TEXT,
        coverage_rate DOUBLE PRECISION,
        hard_risk_triggered INTEGER NOT NULL DEFAULT 0 CHECK (hard_risk_triggered IN (0, 1)),
        risk_penalty DOUBLE PRECISION NOT NULL DEFAULT 0,
        risk_label TEXT NOT NULL DEFAULT '硬风险核查未覆盖',
        risk_tone TEXT NOT NULL DEFAULT 'uncovered',
        risk_qualified_wording TEXT NOT NULL DEFAULT '尚无已保存的硬风险核查快照；数据缺失不代表无风险。',
        reason TEXT NOT NULL DEFAULT '等待评分计算',
        data_gaps_json TEXT NOT NULL DEFAULT '[]',
        as_of TEXT,
        updated_at TEXT NOT NULL,
        technical_score DOUBLE PRECISION,
        fundamental_score DOUBLE PRECISION,
        valuation_score DOUBLE PRECISION,
        event_delta DOUBLE PRECISION NOT NULL DEFAULT 0,
        technical_rating TEXT,
        liquidity_position_score DOUBLE PRECISION,
        risk_lowvol_score DOUBLE PRECISION,
        momentum_score DOUBLE PRECISION,
        momentum_rating TEXT,
        momentum_coverage DOUBLE PRECISION,
        balanced_score DOUBLE PRECISION,
        balanced_rating TEXT,
        balanced_coverage DOUBLE PRECISION,
        value_score DOUBLE PRECISION,
        value_rating TEXT,
        value_coverage DOUBLE PRECISION
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS hot_stocks (
        category TEXT NOT NULL CHECK (category IN ('popularity', 'amount', 'gainers', 'high_score')),
        rank INTEGER NOT NULL CHECK (rank >= 1),
        ts_code TEXT NOT NULL,
        name TEXT NOT NULL,
        industry_name TEXT,
        latest_price DOUBLE PRECISION,
        change_percent DOUBLE PRECISION,
        amount DOUBLE PRECISION,
        score DOUBLE PRECISION,
        rating TEXT,
        hard_risk_triggered INTEGER NOT NULL DEFAULT 0 CHECK (hard_risk_triggered IN (0, 1)),
        risk_label TEXT,
        risk_tone TEXT,
        source_id TEXT,
        as_of TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (category, rank)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS research_jobs (
        job_id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL DEFAULT 'local-owner',
        ts_code TEXT NOT NULL,
        name TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
        stage TEXT NOT NULL DEFAULT 'queued',
        run_id TEXT,
        notification_id TEXT,
        error_code TEXT,
        created_at TEXT NOT NULL,
        started_at TEXT,
        completed_at TEXT,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS runtime_settings (
        setting_key TEXT PRIMARY KEY,
        setting_value TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    # ---- Indexes ----
    "CREATE INDEX IF NOT EXISTS idx_daily_bars_symbol_date ON daily_bars(ts_code, traded_at)",
    "CREATE INDEX IF NOT EXISTS idx_daily_bars_traded_at ON daily_bars(traded_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_security_directory_name ON security_directory(name, ts_code)",
    "CREATE INDEX IF NOT EXISTS idx_scorecards_symbol_time ON research_scorecards(ts_code, as_of DESC)",
    "CREATE INDEX IF NOT EXISTS idx_user_watchlists_user_enabled ON user_watchlists(user_id, enabled, ts_code)",
    "CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON user_sessions(user_id, expires_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_research_runs_user_ts_created ON research_runs(user_id, ts_code, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_research_jobs_user_created ON research_jobs(user_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_research_jobs_status_updated ON research_jobs(status, updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_notifications_user_unread ON notifications(user_id, read_at, created_at DESC)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_notifications_user_dedupe ON notifications(user_id, dedupe_key) WHERE dedupe_key IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_screener_score ON stock_screener_snapshot(score DESC, ts_code ASC)",
    "CREATE INDEX IF NOT EXISTS idx_screener_hot ON stock_screener_snapshot(hot_rank ASC, amount DESC)",
    "CREATE INDEX IF NOT EXISTS idx_screener_amount ON stock_screener_snapshot(amount DESC, ts_code ASC)",
    "CREATE INDEX IF NOT EXISTS idx_screener_change ON stock_screener_snapshot(change_percent DESC, ts_code ASC)",
    "CREATE INDEX IF NOT EXISTS idx_screener_industry ON stock_screener_snapshot(industry_name, score DESC)",
    "CREATE INDEX IF NOT EXISTS idx_screener_csi300 ON stock_screener_snapshot(is_csi300, score DESC)",
    "CREATE INDEX IF NOT EXISTS idx_hot_stocks_cat_rank ON hot_stocks(category, rank ASC)",
    "CREATE INDEX IF NOT EXISTS idx_source_statuses_symbol_domain ON source_statuses(ts_code, domain, updated_at DESC)",
    "CREATE INDEX IF NOT EXISTS idx_verified_events_symbol_time ON verified_events(ts_code, occurred_at DESC)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_csi300_cache_refresh_one_active ON csi300_cache_refresh_runs((1)) WHERE status IN ('queued', 'running')",
)


def upgrade() -> None:
    for stmt in _SCHEMA_STATEMENTS:
        op.execute(stmt)


def downgrade() -> None:
    for table in (
        "runtime_settings",
        "research_jobs",
        "hot_stocks",
        "stock_screener_snapshot",
        "csi300_cache_refresh_items",
        "csi300_cache_refresh_runs",
        "csi300_constituents",
        "csi300_universe_status",
        "market_ranking_items",
        "market_ranking_status",
        "verified_risk_penalties",
        "risk_snapshots",
        "verified_events",
        "source_statuses",
        "valuation_snapshots",
        "scheduled_scan_runs",
        "notifications",
        "research_runs",
        "research_scorecards",
        "peer_industry_profiles",
        "industry_profiles",
        "financial_snapshots",
        "signal_rule_config",
        "signal_events",
        "watchlist",
        "sync_runs",
        "intraday_cache_status",
        "intraday_bars",
        "daily_bars",
        "sources",
        "security_directory",
        "securities",
        "user_settings",
        "user_watchlists",
        "user_sessions",
        "invite_codes",
        "users",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
