"""Environment-backed application configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env", override=False)

@dataclass(frozen=True, slots=True)
class Settings:
    environment: str = "development"
    database_path: Path = Path("data/finscope.db")
    app_version: str = "0.4.0"
    tushare_token: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str = "https://api.deepseek.com"
    llm_model: str = "deepseek-flash"
    llm_enabled: bool = False
    llm_timeout_seconds: float = 90.0
    llm_max_tokens: int = 4096
    scheduled_scan_cache_max_age_days: int = 10
    scheduled_scan_stale_lease_minutes: int = 30
    auto_warmup: bool = False

    def __post_init__(self) -> None:
        if (
            not isinstance(self.scheduled_scan_stale_lease_minutes, int)
            or isinstance(self.scheduled_scan_stale_lease_minutes, bool)
            or self.scheduled_scan_stale_lease_minutes < 1
        ):
            raise ValueError("scheduled_scan_stale_lease_minutes must be a positive integer")

    @classmethod
    def from_env(cls) -> "Settings":
        env_name = os.getenv("FINSCOPE_ENV", "development")
        raw_warmup = os.getenv("FINSCOPE_AUTO_WARMUP")
        if raw_warmup is None or not raw_warmup.strip():
            auto_warmup = env_name.strip().lower() != "test"
        else:
            auto_warmup = raw_warmup.strip().lower() in {"1", "true", "yes", "on"}
        return cls(
            environment=env_name,
            database_path=Path(
                os.getenv("FINSCOPE_DATABASE_PATH", "data/finscope.db")
            ),
            app_version=os.getenv("FINSCOPE_APP_VERSION", "0.4.0"),
            tushare_token=os.getenv("TUSHARE_TOKEN") or None,
            llm_api_key=os.getenv("LLM_API_KEY") or None,
            llm_base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com"),
            llm_model=os.getenv("LLM_MODEL", "deepseek-flash"),
            llm_enabled=os.getenv("FINSCOPE_LLM_ENABLED", "false").strip().lower()
            in {"1", "true", "yes", "on"},
            llm_timeout_seconds=float(os.getenv("LLM_TIMEOUT_SECONDS", "90")),
            llm_max_tokens=int(os.getenv("LLM_MAX_TOKENS", "4096")),
            scheduled_scan_cache_max_age_days=int(
                os.getenv("SCHEDULED_SCAN_CACHE_MAX_AGE_DAYS", "10")
            ),
            scheduled_scan_stale_lease_minutes=int(
                os.getenv("SCHEDULED_SCAN_STALE_LEASE_MINUTES", "30")
            ),
            auto_warmup=auto_warmup,
        )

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
