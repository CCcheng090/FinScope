"""Contract tests for the production deployment artefacts.

The checks deliberately inspect configuration rather than build images, so they
remain safe and deterministic in local development and CI.
"""

from __future__ import annotations

from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _compose() -> dict:
    yaml = pytest.importorskip("yaml")
    result = yaml.safe_load(_read("docker-compose.yml"))
    assert isinstance(result, dict)
    return result


def test_dockerfile_installs_project_and_runs_as_non_root_user() -> None:
    dockerfile = _read("Dockerfile")

    assert "node:22-alpine" in dockerfile
    assert "npm ci" in dockerfile
    assert "npm run build" in dockerfile
    assert "python:3.11-slim" in dockerfile
    assert "pip install ." in dockerfile
    assert "web/dist" in dockerfile
    assert "USER finscope" in dockerfile
    assert "EXPOSE 8000" in dockerfile
    assert "finscope.api.main:create_app" in dockerfile


def test_dockerignore_excludes_secrets_state_and_repository_metadata() -> None:
    ignored = set(_read(".dockerignore").splitlines())

    for required in (
        ".env",
        "data/",
        ".git",
        "__pycache__/",
        ".pytest_cache/",
        "web/node_modules/",
        "web/dist/",
    ):
        assert required in ignored


def test_compose_separates_web_and_scheduler_with_shared_database_volume() -> None:
    compose = _compose()
    services = compose["services"]
    web = services["web"]
    scheduler = services["scheduler"]

    assert " ".join(web["command"]) == (
        "python -m uvicorn finscope.api.main:create_app --factory --host 0.0.0.0 --port 8000"
    )
    assert " ".join(scheduler["command"]) == "python -m finscope.cli scheduler"
    assert web["environment"]["FINSCOPE_DATABASE_PATH"] == "/app/data/finscope.db"
    assert web["environment"]["FINSCOPE_STATIC_DIR"] == "/app/web/dist"
    assert scheduler["environment"]["FINSCOPE_DATABASE_PATH"] == "/app/data/finscope.db"
    assert web["environment"]["FINSCOPE_LLM_ENABLED"] == "${FINSCOPE_LLM_ENABLED:-false}"
    assert scheduler["environment"]["FINSCOPE_LLM_ENABLED"] == "false"
    for service in (web, scheduler):
        assert service["environment"]["FINSCOPE_ENV"] == "${FINSCOPE_ENV:-production}"
    assert {"TUSHARE_TOKEN", "LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"}.isdisjoint(
        scheduler["environment"]
    )
    assert "finscope-data:/app/data" in web["volumes"]
    assert "finscope-data:/app/data" in scheduler["volumes"]
    assert compose["volumes"]["finscope-data"] is None
    assert scheduler["restart"] == "unless-stopped"
    assert scheduler["network_mode"] == "none"
    assert "network_mode" not in web


def test_web_healthcheck_is_local_and_deployment_contains_no_external_services() -> None:
    compose = _compose()
    web = compose["services"]["web"]
    healthcheck = web["healthcheck"]

    assert "localhost:8000/api/v1/operations/health" in str(healthcheck["test"])
    assert set(compose["services"]) == {"web", "scheduler"}


def test_env_example_has_only_safe_placeholders_and_operational_schedule_settings() -> None:
    env_example = _read(".env.example")

    for required in (
        "TUSHARE_TOKEN=",
        "LLM_API_KEY=",
        "LLM_BASE_URL=",
        "LLM_MODEL=",
        "SCHEDULED_SCAN_CACHE_MAX_AGE_DAYS=",
        "SCHEDULED_SCAN_STALE_LEASE_MINUTES=",
        "FINSCOPE_LLM_ENABLED=false",
    ):
        assert required in env_example
    assert "sk-" not in env_example
    assert "example_tushare_token" not in env_example
