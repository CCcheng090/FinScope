"""Celery application configuration for FinScope background queues.

Broker defaults to ``FINSCOPE_CELERY_BROKER_URL`` (or ``FINSCOPE_REDIS_URL``).
When neither is set (local SQLite/thread development or unit tests), falls back
to Celery's in-memory transport so importing this module has zero network side
effects. Switching from Redis to RabbitMQ in Phase 2 requires changing only
``FINSCOPE_CELERY_BROKER_URL=amqp://...``.
"""

from __future__ import annotations

from celery import Celery
from celery.schedules import crontab

from finscope.config import Settings


def _resolve_broker_url() -> str:
    try:
        settings = Settings.from_env()
        return settings.effective_celery_broker_url or "memory://"
    except Exception:
        return "memory://"


celery_app = Celery(
    "finscope",
    broker=_resolve_broker_url(),
    include=["finscope.workers.tasks"],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    result_backend=None,
    timezone="Asia/Shanghai",
    enable_utc=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_soft_time_limit=480,
    task_time_limit=540,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": 900},
    task_default_queue="llm.research",
    task_routes={
        "finscope.workers.tasks.run_research_job_task": {"queue": "llm.research"},
        "finscope.workers.tasks.run_market_warmup_task": {"queue": "market.scheduled"},
        "finscope.workers.tasks.recover_stale_research_jobs_task": {"queue": "market.scheduled"},
    },
    beat_schedule={
        "weekday-eod-market-warmup": {
            "task": "finscope.workers.tasks.run_market_warmup_task",
            "schedule": crontab(day_of_week="mon-fri", hour=15, minute=40),
            "kwargs": {"force": True},
        },
        "recover-stale-research-jobs": {
            "task": "finscope.workers.tasks.recover_stale_research_jobs_task",
            "schedule": 600.0,
            "kwargs": {"stale_minutes": 15},
        },
    },
)
