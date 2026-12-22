"""Standalone operations entrypoints; the HTTP API server never starts these jobs."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from finscope.config import Settings
from finscope.services.auth import AuthError, AuthService
from finscope.services.scheduled_scan import SHANGHAI_TIMEZONE, run_scheduled_cache_scan
from finscope.storage import DEFAULT_LOCAL_USER_ID, SQLiteRepository, create_repository


SCHEDULER_TIMEZONE = SHANGHAI_TIMEZONE.key
SCHEDULED_SCAN_JOB_ID = "finscope_watchlist_cache_scan"


def _scheduled_scan_summary(repository: SQLiteRepository) -> dict[str, str | None] | None:
    """Return only the safe operational fields of the latest scan ledger row."""

    latest = repository.latest_scheduled_scan_run()
    if latest is None:
        return None
    return {
        "status": latest.status,
        "scope": latest.scope,
        "trading_date": latest.trading_date,
        "error_code": latest.error_code,
    }


def _health_state(*, daily_bar_count: int, latest_scan: dict[str, str | None] | None) -> str:
    """Classify the local cache without treating normal empty states as errors."""

    if latest_scan is not None:
        status = latest_scan["status"]
        if status == "failed":
            return "scheduled_failed"
        if status == "running":
            return "scheduled_running"
    return "cache_ready" if daily_bar_count else "no_cache"


def build_local_health_report(database_path: str | Path) -> dict[str, object]:
    """Inspect local SQLite state only; this function never calls providers or an LLM."""

    repository = SQLiteRepository(database_path)
    daily_bar_count = repository.count_daily_bars()
    latest_cache_at = repository.latest_data_time()
    latest_scan = _scheduled_scan_summary(repository)
    return {
        "schema_ready": True,
        "database_path": str(repository.database_path),
        "daily_bar_count": daily_bar_count,
        "latest_cache_at": latest_cache_at.isoformat() if latest_cache_at else None,
        "latest_scheduled_scan": latest_scan,
        "state": _health_state(daily_bar_count=daily_bar_count, latest_scan=latest_scan),
    }


def _run_health(database_path: str | Path) -> int:
    """Print a credential-free health document and reserve failures for local DB errors."""

    try:
        report = build_local_health_report(database_path)
    except (OSError, sqlite3.Error, ValueError):
        # Avoid surfacing raw filesystem or SQL details because paths and SQL
        # errors are not useful for a safe, copyable operational status.
        report = {
            "schema_ready": False,
            "database_path": str(database_path),
            "daily_bar_count": None,
            "latest_cache_at": None,
            "latest_scheduled_scan": None,
            "state": "local_database_error",
            "error_code": "database_unavailable",
        }
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
        return 1
    print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    return 0


def create_scheduler(job):
    """Create, but do not start, the weekday 18:00 cache-only scheduler."""

    timezone = ZoneInfo(SCHEDULER_TIMEZONE)
    scheduler = BackgroundScheduler(timezone=timezone)
    scheduler.add_job(
        job,
        CronTrigger(day_of_week="mon-fri", hour=18, minute=0, timezone=timezone),
        id=SCHEDULED_SCAN_JOB_ID,
        replace_existing=True,
    )
    return scheduler


def _run_from_settings(settings: Settings, *, retry_failed: bool = False):
    repository = create_repository(settings)
    return run_scheduled_cache_scan(
        repository,
        as_of=datetime.now(SHANGHAI_TIMEZONE),
        cache_max_age_days=settings.scheduled_scan_cache_max_age_days,
        stale_lease_after=timedelta(minutes=settings.scheduled_scan_stale_lease_minutes),
        retry_failed=retry_failed,
    )


def _run_create_admin(
    settings: Settings,
    *,
    email: str,
    password: str | None,
    display_name: str,
) -> int:
    resolved_password = password if password is not None else getpass.getpass("Admin password: ")
    repository = create_repository(settings)
    try:
        user = AuthService(repository, settings).create_admin_account(
            email=email,
            password=resolved_password,
            display_name=display_name,
        )
    except AuthError as exc:
        print(json.dumps({"error": exc.code, "message": exc.message}, ensure_ascii=False))
        return 1
    print(
        json.dumps(
            {
                "user_id": user.user_id,
                "email": user.email,
                "display_name": user.display_name,
                "role": user.role,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


def _run_create_invite(
    settings: Settings,
    *,
    created_by: str | None,
    max_uses: int,
    expires_days: int | None,
    note: str,
    code: str | None,
    brief_quota: int | None = None,
) -> int:
    repository = create_repository(settings)
    creator_id = DEFAULT_LOCAL_USER_ID
    if created_by:
        by_email = repository.get_user_by_email(created_by)
        creator_id = by_email.user_id if by_email is not None else created_by
    record = AuthService(repository, settings).create_invite(
        created_by_user_id=creator_id,
        max_uses=max_uses,
        expires_days=expires_days,
        note=note,
        code=code,
        initial_brief_quota=brief_quota,
    )
    print(
        json.dumps(
            {
                "code": record.code,
                "initial_brief_quota": record.initial_brief_quota,
                "max_uses": record.max_uses,
                "expires_at": record.expires_at.isoformat() if record.expires_at else None,
                "note": record.note,
            },
            ensure_ascii=False,
            sort_keys=True,
        )
    )
    return 0


def _scheduled_outcome_report(outcome) -> dict[str, object]:
    """Serialize only bounded ledger fields, never settings or exception details."""

    if outcome is None:  # Supports lightweight embedded callers with no returned outcome.
        return {"status": "completed", "error_code": None}
    report: dict[str, object] = {
        "status": outcome.status,
        "error_code": outcome.error_code,
    }
    run = outcome.run
    if run is not None:
        report.update(
            scope=run.scope,
            trading_date=run.trading_date,
            scanned_count=run.scanned_count,
            candidate_count=run.candidate_count,
            notification_count=run.notification_count,
        )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m finscope.cli")
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("health", help="print offline local SQLite health as JSON")
    scheduler_command = subcommands.add_parser("scheduler", help="start cache-only scheduled scan")
    scheduler_command.add_argument(
        "--run-once", action="store_true", help="run one local-cache scan immediately then exit",
    )
    scheduler_command.add_argument(
        "--retry-failed",
        action="store_true",
        help="explicitly retry today's failed ledger entry (requires --run-once)",
    )
    admin_command = subcommands.add_parser("create-admin", help="create an administrator account")
    admin_command.add_argument("--email", required=True, help="admin email address")
    admin_command.add_argument("--password", default=None, help="admin password (prompted if omitted)")
    admin_command.add_argument("--name", default="管理员", help="display name")

    invite_command = subcommands.add_parser("create-invite", help="generate a beta invite code")
    invite_command.add_argument("--created-by", default=None, help="creator admin email or user_id")
    invite_command.add_argument("--max-uses", type=int, default=5, help="maximum redemptions")
    invite_command.add_argument("--expires-days", type=int, default=30, help="validity in days (0 = never)")
    invite_command.add_argument("--note", default="", help="internal note")
    grant = subcommands.add_parser("grant-quota", help="adjust a user trial quota")
    grant.add_argument("--email", required=True)
    amount = grant.add_mutually_exclusive_group(required=True)
    amount.add_argument("--add", type=int)
    amount.add_argument("--set-total", type=int)
    grant.add_argument("--note", default="")
    invite_command.add_argument("--brief-quota", type=int)
    invite_command.add_argument("--code", default=None, help="optional explicit invite code")

    arguments = parser.parse_args(argv)
    if (
        arguments.command == "scheduler"
        and arguments.retry_failed
        and not arguments.run_once
    ):
        parser.error("--retry-failed requires --run-once")

    if arguments.command == "health":
        # Health deliberately avoids Settings.from_env(): malformed scheduler
        # values must not prevent a local database-only inspection.
        return _run_health(Path(os.getenv("FINSCOPE_DATABASE_PATH", "data/finscope.db")))
    settings = Settings.from_env()
    if arguments.command == "create-admin":
        return _run_create_admin(
            settings,
            email=arguments.email,
            password=arguments.password,
            display_name=arguments.name,
        )
    if arguments.command == "grant-quota":
        from finscope.services.auth import brief_quota

        repository = create_repository(settings)
        user = repository.get_user_by_email(arguments.email)
        if user is None:
            parser.error("user not found")
        try:
            user = repository.adjust_user_brief_quota(
                user.user_id, delta=arguments.add, set_total=arguments.set_total,
                note=arguments.note, actor_user_id="cli",
            )
        except ValueError as exc:
            parser.error(str(exc))
        print(json.dumps(dict(user_id=user.user_id, email=user.email,
                              brief_quota=brief_quota(user, cloud=True))))
        return 0
    if arguments.command == "create-invite":
        if arguments.brief_quota is not None and not 0 <= arguments.brief_quota <= 1000:
            parser.error("--brief-quota must be between 0 and 1000")
        expires_days = arguments.expires_days if arguments.expires_days > 0 else None
        return _run_create_invite(
            settings,
            created_by=arguments.created_by,
            max_uses=arguments.max_uses,
            expires_days=expires_days,
            note=arguments.note,
            code=arguments.code,
            brief_quota=arguments.brief_quota,
        )
    if arguments.command != "scheduler":  # pragma: no cover - argparse owns this boundary
        return 2
    if arguments.run_once:
        outcome = _run_from_settings(settings, retry_failed=arguments.retry_failed)
        print(json.dumps(_scheduled_outcome_report(outcome), ensure_ascii=False, sort_keys=True))
        return 1 if outcome is not None and outcome.status == "failed" else 0

    scheduler = create_scheduler(lambda: _run_from_settings(settings))
    scheduler.start()
    try:
        Event().wait()
    except KeyboardInterrupt:
        scheduler.shutdown(wait=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
