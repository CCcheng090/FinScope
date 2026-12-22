"""Environment-backed application configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)

DEFAULT_ALLOWED_ORIGINS: tuple[str, ...] = (
    "http://localhost:5173",
    "http://127.0.0.1:5173",
)


@dataclass(frozen=True, slots=True)
class Settings:
    environment: str = "development"
    database_path: Path = Path("data/finscope.db")
    database_url: str | None = None
    redis_url: str | None = None
    celery_broker_url: str | None = None
    task_backend: str = "thread"
    default_trial_brief_quota: int = 5
    auth_required: bool = False
    jwt_secret: str | None = None
    jwt_access_ttl_minutes: int = 15
    refresh_token_ttl_days: int = 14
    cookie_secure: bool = False
    master_encryption_key: str | None = None
    allowed_origins: tuple[str, ...] = DEFAULT_ALLOWED_ORIGINS
    max_concurrent_jobs_per_user: int = 2
    app_version: str = "1.0.0"
    tushare_token: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str = "https://api.deepseek.com"
    llm_model: str = "deepseek-flash"
    llm_enabled: bool = False
    llm_timeout_seconds: float = 180.0
    llm_max_tokens: int = 8192
    llm_thinking_mode: str = "auto"
    llm_debate_rounds: int = 2
    agent_strategy_pack_id: str = "institutional_balanced"
    scoring_strategy_id: str = "attention_v4_a_share_balanced"
    scheduled_scan_cache_max_age_days: int = 10
    scheduled_scan_stale_lease_minutes: int = 30
    auto_warmup: bool = False

    def __post_init__(self) -> None:
        if type(self.default_trial_brief_quota) is not int or self.default_trial_brief_quota < 0:
            raise ValueError("default_trial_brief_quota must be a non-negative integer")
        if (
            not isinstance(self.scheduled_scan_stale_lease_minutes, int)
            or isinstance(self.scheduled_scan_stale_lease_minutes, bool)
            or self.scheduled_scan_stale_lease_minutes < 1
        ):
            raise ValueError("scheduled_scan_stale_lease_minutes must be a positive integer")
        if self.llm_thinking_mode not in {"auto", "enabled", "disabled"}:
            raise ValueError("llm_thinking_mode must be one of auto, enabled, disabled")
        if (
            not isinstance(self.llm_debate_rounds, int)
            or isinstance(self.llm_debate_rounds, bool)
            or not 1 <= self.llm_debate_rounds <= 3
        ):
            raise ValueError("llm_debate_rounds must be an integer between 1 and 3")
        if self.task_backend not in {"thread", "celery"}:
            raise ValueError("task_backend must be 'thread' or 'celery'")
        if self.jwt_access_ttl_minutes < 1 or self.refresh_token_ttl_days < 1:
            raise ValueError("token TTL settings must be positive integers")
        if self.max_concurrent_jobs_per_user < 1:
            raise ValueError("max_concurrent_jobs_per_user must be a positive integer")
        if self.auth_required:
            if not self.jwt_secret or len(self.jwt_secret.strip()) < 32:
                raise ValueError(
                    "FINSCOPE_JWT_SECRET (>=32 chars) is required when FINSCOPE_AUTH_REQUIRED=true"
                )
            if not self.master_encryption_key or not self.master_encryption_key.strip():
                raise ValueError(
                    "FINSCOPE_MASTER_ENCRYPTION_KEY (or FINSCOPE_MASTER_KEY) is required when FINSCOPE_AUTH_REQUIRED=true"
                )

    @classmethod
    def from_env(cls) -> "Settings":
        env_name = os.getenv("FINSCOPE_ENV", "development")
        raw_warmup = os.getenv("FINSCOPE_AUTO_WARMUP")
        if raw_warmup is None or not raw_warmup.strip():
            auto_warmup = env_name.strip().lower() != "test"
        else:
            auto_warmup = raw_warmup.strip().lower() in {"1", "true", "yes", "on"}
        raw_thinking = os.getenv("LLM_THINKING_MODE", "auto").strip().lower()
        thinking_mode = raw_thinking if raw_thinking in {"auto", "enabled", "disabled"} else "auto"
        try:
            raw_rounds = int(os.getenv("LLM_DEBATE_ROUNDS", "2"))
            debate_rounds = min(3, max(1, raw_rounds))
        except ValueError:
            debate_rounds = 2
        raw_origins = os.getenv("FINSCOPE_ALLOWED_ORIGINS", "").strip()
        allowed_origins = (
            tuple(item.strip() for item in raw_origins.split(",") if item.strip())
            if raw_origins
            else DEFAULT_ALLOWED_ORIGINS
        )
        raw_backend = os.getenv("FINSCOPE_TASK_BACKEND", "thread").strip().lower()
        task_backend = raw_backend if raw_backend in {"thread", "celery"} else "thread"
        return cls(
            environment=env_name,
            database_path=Path(
                os.getenv("FINSCOPE_DATABASE_PATH", "data/finscope.db")
            ),
            database_url=(os.getenv("FINSCOPE_DATABASE_URL") or "").strip() or None,
            redis_url=(os.getenv("FINSCOPE_REDIS_URL") or "").strip() or None,
            celery_broker_url=(
                os.getenv("FINSCOPE_CELERY_BROKER_URL")
                or os.getenv("CELERY_BROKER_URL")
                or ""
            ).strip() or None,
            task_backend=task_backend,
            default_trial_brief_quota=int(os.getenv("FINSCOPE_DEFAULT_TRIAL_BRIEF_QUOTA", "5")),
            auth_required=os.getenv("FINSCOPE_AUTH_REQUIRED", "false").strip().lower()
            in {"1", "true", "yes", "on"},
            jwt_secret=(os.getenv("FINSCOPE_JWT_SECRET") or "").strip() or None,
            jwt_access_ttl_minutes=int(os.getenv("FINSCOPE_JWT_ACCESS_TTL_MINUTES", "15")),
            refresh_token_ttl_days=int(os.getenv("FINSCOPE_REFRESH_TOKEN_TTL_DAYS", "14")),
            cookie_secure=os.getenv("FINSCOPE_COOKIE_SECURE", "false").strip().lower()
            in {"1", "true", "yes", "on"},
            master_encryption_key=(
                os.getenv("FINSCOPE_MASTER_ENCRYPTION_KEY")
                or os.getenv("FINSCOPE_MASTER_KEY")
                or ""
            ).strip() or None,
            allowed_origins=allowed_origins,
            max_concurrent_jobs_per_user=int(
                os.getenv("FINSCOPE_MAX_CONCURRENT_JOBS_PER_USER", "2")
            ),
            app_version=os.getenv("FINSCOPE_APP_VERSION", "1.0.0"),
            tushare_token=os.getenv("TUSHARE_TOKEN") or None,
            llm_api_key=os.getenv("LLM_API_KEY") or None,
            llm_base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com"),
            llm_model=os.getenv("LLM_MODEL", "deepseek-flash"),
            llm_enabled=os.getenv("FINSCOPE_LLM_ENABLED", "false").strip().lower()
            in {"1", "true", "yes", "on"},
            llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "180")),
            llm_max_tokens=int(os.getenv("LLM_MAX_TOKENS", "8192")),
            llm_thinking_mode=thinking_mode,
            llm_debate_rounds=debate_rounds,
            agent_strategy_pack_id=os.getenv(
                "AGENT_STRATEGY_PACK_ID", "institutional_balanced"
            ).strip()
            or "institutional_balanced",
            scoring_strategy_id=os.getenv(
                "SCORING_STRATEGY_ID", "attention_v4_a_share_balanced"
            ).strip()
            or "attention_v4_a_share_balanced",
            scheduled_scan_cache_max_age_days=int(
                os.getenv("SCHEDULED_SCAN_CACHE_MAX_AGE_DAYS", "10")
            ),
            scheduled_scan_stale_lease_minutes=int(
                os.getenv("SCHEDULED_SCAN_STALE_LEASE_MINUTES", "30")
            ),
            auto_warmup=auto_warmup,
        )

    @property
    def uses_postgres(self) -> bool:
        return bool(self.database_url and self.database_url.lower().startswith(("postgres://", "postgresql://")))

    @property
    def effective_celery_broker_url(self) -> str | None:
        if self.celery_broker_url:
            return self.celery_broker_url
        if self.redis_url:
            return self.redis_url
        return None

    @property
    def has_tushare_token(self) -> bool:
        """Return credential availability without exposing the secret value."""

        return self.tushare_token is not None

    @property
    def has_llm_api_key(self) -> bool:
        return self.llm_api_key is not None

    @property
    def can_use_llm(self) -> bool:
        return self.llm_enabled and self.has_llm_api_key


class _LazySettings:
    """Delay environment validation until the interactive app actually needs it.

    Operational commands such as ``finscope.cli health`` intentionally inspect
    only a local database path.  Loading scheduler-only integer settings during
    module import would make that safe health command fail before it can report
    anything useful.
    """

    def __init__(self) -> None:
        self._resolved: Settings | None = None

    def _get(self) -> Settings:
        if self._resolved is None:
            self._resolved = Settings.from_env()
        return self._resolved

    def __getattr__(self, name: str):
        return getattr(self._get(), name)


settings = _LazySettings()
