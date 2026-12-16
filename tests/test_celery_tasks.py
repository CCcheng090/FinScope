"""Tests for Celery workers, stale job recovery, Redis fallback primitives, and prod deploy contracts."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from finscope.config import Settings
from finscope.infra.redis_client import RedisService
from finscope.services.actions import ActionOutcome
from finscope.storage import SQLiteRepository
from finscope.workers.celery_app import celery_app
from finscope.workers.tasks import execute_research_job, recover_stale_research_jobs


ROOT = Path(__file__).resolve().parents[1]


def test_redis_service_in_process_fallback_lock_rate_limit_and_cache() -> None:
    redis = RedisService(None)
    assert redis.enabled is False

    # Exclusive lock blocks concurrent acquisition
    with redis.distributed_lock("enrich:600519.SH", ttl_seconds=60) as first:
        assert first is True
        with redis.distributed_lock("enrich:600519.SH", ttl_seconds=60) as second:
            assert second is False
    # Released cleanly
    with redis.distributed_lock("enrich:600519.SH", ttl_seconds=60) as third:
        assert third is True

    # Rate limit enforcement
    assert redis.check_rate_limit("login:1.2.3.4", max_requests=2, window_seconds=60) == (True, 1)
    assert redis.check_rate_limit("login:1.2.3.4", max_requests=2, window_seconds=60) == (True, 0)
    assert redis.check_rate_limit("login:1.2.3.4", max_requests=2, window_seconds=60) == (False, 0)

    # JSON cache + prefix invalidation
    redis.cache_set_json("screener:all:p1", {"total": 5000}, ttl_seconds=60)
    redis.cache_set_json("screener:hot:p1", {"total": 20}, ttl_seconds=60)
    redis.cache_set_json("other:key", {"ok": True}, ttl_seconds=60)
    assert redis.cache_get_json("screener:all:p1") == {"total": 5000}
    assert redis.cache_delete_prefix("screener:") == 2
    assert redis.cache_get_json("screener:all:p1") is None
    assert redis.cache_get_json("other:key") == {"ok": True}


def test_execute_research_job_updates_job_and_persists_user_scoped_failure(tmp_path) -> None:
    settings = Settings(database_path=tmp_path / "jobs.sqlite3")
    repo = SQLiteRepository(settings.database_path)
    redis = RedisService(None)

    # Success path
    job_ok = repo.create_research_job(
        job_id="job-ok-1", ts_code="600519.SH", name="贵州茅台", user_id="user-1",
    )
    ok_service = SimpleNamespace(
        generate_research=lambda *_a, **_kw: ActionOutcome(
            "research", "succeeded", details={"run_id": "run-ok-1", "notification_id": "n-1"},
        )
    )
    res_ok = execute_research_job(
        job_id=job_ok.job_id,
        user_id="user-1",
        ts_code="600519.SH",
        stock_name="贵州茅台",
        repository=repo,
        settings=settings,
        redis=redis,
        action_service=ok_service,
    )
    assert res_ok == {"job_id": "job-ok-1", "status": "succeeded", "run_id": "run-ok-1"}
    stored_ok = repo.get_research_job("job-ok-1", user_id="user-1")
    assert stored_ok is not None
    assert stored_ok.status == "succeeded"
    assert stored_ok.run_id == "run-ok-1"

    # Failure path persists failure notification scoped to user-2 only
    job_fail = repo.create_research_job(
        job_id="job-fail-1", ts_code="000001.SZ", name="平安银行", user_id="user-2",
    )
    fail_service = SimpleNamespace(
        generate_research=lambda *_a, **_kw: ActionOutcome(
            "research", "failed", "llm_insufficient_balance",
        )
    )
    res_fail = execute_research_job(
        job_id=job_fail.job_id,
        user_id="user-2",
        ts_code="000001.SZ",
        stock_name="平安银行",
        repository=repo,
        settings=settings,
        redis=redis,
        action_service=fail_service,
    )
    assert res_fail["status"] == "failed"
    assert res_fail["error_code"] == "llm_insufficient_balance"
    user2_notices = repo.list_notifications(user_id="user-2")
    assert len(user2_notices) == 1
    assert "余额不足" in user2_notices[0].title
    assert repo.list_notifications(user_id="user-1") == []


def test_recover_stale_research_jobs_marks_old_jobs_failed_and_keeps_fresh(tmp_path) -> None:
    repo = SQLiteRepository(tmp_path / "stale.sqlite3")
    stale = repo.create_research_job(
        job_id="job-stale-1", ts_code="600519.SH", name="贵州茅台", user_id="user-stale",
    )
    fresh = repo.create_research_job(
        job_id="job-fresh-1", ts_code="000001.SZ", name="平安银行", user_id="user-fresh",
    )
    old_ts = (datetime.now() - timedelta(minutes=30)).isoformat()
    with repo._connection() as conn:
        conn.execute(
            "UPDATE research_jobs SET updated_at = ? WHERE job_id = ?",
            (old_ts, stale.job_id),
        )
        conn.commit()

    recovered = recover_stale_research_jobs(repo, stale_minutes=15, redis=RedisService(None))
    assert recovered == 1

    reloaded_stale = repo.get_research_job(stale.job_id, user_id="user-stale")
    reloaded_fresh = repo.get_research_job(fresh.job_id, user_id="user-fresh")
    assert reloaded_stale is not None and reloaded_stale.status == "failed"
    assert reloaded_stale.error_code == "llm_timeout"
    assert reloaded_fresh is not None and reloaded_fresh.status == "queued"
    assert len(repo.list_notifications(user_id="user-stale")) == 1
    assert repo.list_notifications(user_id="user-fresh") == []


def test_celery_queues_beat_and_prod_deploy_artifacts() -> None:
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.worker_prefetch_multiplier == 1
    assert celery_app.conf.timezone == "Asia/Shanghai"
    assert "weekday-eod-market-warmup" in celery_app.conf.beat_schedule
    assert "recover-stale-research-jobs" in celery_app.conf.beat_schedule

    yaml = pytest.importorskip("yaml")
    prod = yaml.safe_load((ROOT / "docker-compose.prod.yml").read_text(encoding="utf-8"))
    assert {"nginx", "api", "worker-llm", "worker-market", "beat", "postgres", "redis"}.issubset(
        prod["services"].keys()
    )
    nginx_conf = (ROOT / "deploy" / "nginx.conf").read_text(encoding="utf-8")
    assert "proxy_buffering off;" in nginx_conf
    assert "limit_req_zone" in nginx_conf

    env_prod = (ROOT / ".env.prod.example").read_text(encoding="utf-8")
    assert "FINSCOPE_JWT_SECRET=" in env_prod
    assert "FINSCOPE_MASTER_ENCRYPTION_KEY=" in env_prod
    assert "sk-" not in env_prod
