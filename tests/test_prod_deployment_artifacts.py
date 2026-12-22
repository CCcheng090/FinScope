"""Offline contracts for the multi-tenant production stack."""

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
STREAM_PATH = "^/api/v1/research-runs/jobs/[^/]+/stream$"
PROXY_NETWORKS = {"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"}


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def compose() -> dict:
    yaml = pytest.importorskip("yaml")
    return yaml.safe_load(_read("docker-compose.prod.yml"))


def test_app_package_includes_builtin_strategies_and_agent_presets() -> None:
    setuptools = tomllib.loads(_read("pyproject.toml"))["tool"]["setuptools"]
    patterns = setuptools.get("package-data", {}).get("finscope", [])
    source = ROOT / "src" / "finscope"
    for pattern in ("research/strategies/*.json", "agents/presets/*.json"):
        assert pattern in patterns
        assert len(list(source.glob(pattern))) >= 3


def test_celery_redis_client_is_compatible_in_both_install_paths() -> None:
    import redis
    from kombu.transport.redis import Channel

    # Exercise Kombu's version guard without opening a broker connection.
    channel = Channel.__new__(Channel)
    assert channel._get_client() is redis.Redis
    client = "redis>=6.1.0,<7"
    assert client in tomllib.loads(_read("pyproject.toml"))["project"]["dependencies"]
    assert client in _read("requirements.txt").splitlines()


def test_alembic_logging_loads_before_migrations() -> None:
    # Run the same fileConfig call as alembic/env.py without replacing pytest's loggers.
    subprocess.run(
        [sys.executable, "-c", "from logging.config import fileConfig; fileConfig('alembic.ini')"],
        cwd=ROOT,
        check=True,
    )


def test_app_installs_curl_and_ca_certificates_before_dropping_privileges() -> None:
    app = _read("Dockerfile").split("FROM python:3.11-slim AS app", 1)[1]
    setup, user, _ = app.partition("USER finscope")
    assert user
    assert "apt-get install -y --no-install-recommends curl ca-certificates" in setup
    assert "rm -rf /var/lib/apt/lists/*" in setup


def test_only_caddy_publishes_ports_and_persists_tls_state(compose: dict) -> None:
    services = compose["services"]
    assert {"nginx", "api", "worker-llm", "worker-market", "beat", "postgres", "redis"} <= services.keys()
    caddy = services["caddy"]
    assert caddy["image"] == "caddy:2-alpine"
    assert set(caddy["ports"]) == {"80:80", "443:443"}
    assert caddy["environment"]["FINSCOPE_DOMAIN"] == "${FINSCOPE_DOMAIN:-finscope.studio}"
    assert caddy["depends_on"]["nginx"]["condition"] == "service_started"
    assert {"caddy-data", "caddy-config"} <= compose["volumes"].keys()
    assert {
        "./deploy/Caddyfile:/etc/caddy/Caddyfile:ro",
        "caddy-data:/data",
        "caddy-config:/config",
    } <= set(caddy["volumes"])
    for name, service in services.items():
        assert service.get("network_mode") != "host", name
        if name != "caddy":
            assert "ports" not in service, name


def test_every_service_rotates_logs(compose: dict) -> None:
    for name, service in compose["services"].items():
        assert service["logging"] == {
            "driver": "json-file",
            "options": {"max-size": "20m", "max-file": "3"},
        }, name


def test_workers_wait_for_migrations_and_limit_memory_use(compose: dict) -> None:
    services = compose["services"]
    api = services["api"]
    assert "alembic upgrade head && python -m uvicorn" in " ".join(api["command"])
    assert "/api/v1/operations/health" in " ".join(api["healthcheck"]["test"])
    for name in ("worker-llm", "worker-market", "beat", "nginx"):
        assert services[name]["depends_on"]["api"]["condition"] == "service_healthy"

    llm = services["worker-llm"]["command"]
    assert "--pool=threads" in llm
    assert "--concurrency=${CELERY_LLM_CONCURRENCY:-4}" in llm
    assert "--concurrency=${CELERY_MARKET_CONCURRENCY:-1}" in services["worker-market"]["command"]
    redis = services["redis"]["command"]
    assert redis[redis.index("--maxmemory") + 1] == "128mb"


def test_caddy_flushes_sse_immediately() -> None:
    config = _read("deploy/Caddyfile")
    assert "{$FINSCOPE_DOMAIN:finscope.studio}" in config
    assert f"@sse path_regexp {STREAM_PATH}" in config
    stream, default = config.split("handle @sse {", 1)[1].split("handle {", 1)
    assert "flush_interval -1" in stream
    for handler in (stream, default):
        assert "reverse_proxy nginx:80" in handler
        assert "header_up X-Forwarded-Proto {scheme}" in handler


def test_nginx_restores_client_ip_and_forwards_https_to_uvicorn(compose: dict) -> None:
    config = _read("deploy/nginx.conf")
    api_env = compose["services"]["api"]["environment"]
    assert set(api_env["FORWARDED_ALLOW_IPS"].split(",")) == PROXY_NETWORKS
    for network in PROXY_NETWORKS:
        assert f"set_real_ip_from {network};" in config
    assert "real_ip_header X-Forwarded-For;" in config
    assert "real_ip_recursive on;" in config
    assert "map $http_x_forwarded_proto $finscope_proto" in config
    assert "default $scheme;" in config
    assert "https https;" in " ".join(config.split())
    for location in ("~ ^/api/v1/auth/(login|register)$", f"~ {STREAM_PATH}", "/api/"):
        block = config.split(f"location {location} {{", 1)[1].split("}", 1)[0]
        assert "proxy_set_header X-Forwarded-Proto $finscope_proto;" in block
        assert "proxy_set_header X-Forwarded-For $remote_addr;" in block
        if STREAM_PATH in location:
            assert "proxy_buffering off;" in block


def test_production_template_has_https_defaults_and_only_placeholders() -> None:
    template = _read(".env.prod.example")
    if "sk-" in template or "PRIVATE KEY" in template:
        pytest.fail("Remove credentials from the production template")
    values = {}
    placeholders = {
        "POSTGRES_PASSWORD": "CHANGE_ME_STRONG_DB_PASSWORD",
        "FINSCOPE_JWT_SECRET": "CHANGE_ME_GENERATE_64_CHAR_HEX_SECRET",
        "FINSCOPE_MASTER_ENCRYPTION_KEY": "CHANGE_ME_GENERATE_BASE64_32B_KEY",
        "TUSHARE_TOKEN": "",
        "FINSCOPE_CELERY_BROKER_URL": "redis://redis:6379/1",
    }
    for line in template.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        name, value = line.split("=", 1)
        if name in placeholders and value != placeholders[name]:
            pytest.fail(f"Unsafe value for {name} in the production template")
        values[name] = value
    assert placeholders.keys() <= values.keys()
    assert "LLM_API_KEY" not in values
    assert values["FINSCOPE_DOMAIN"] == "finscope.studio"
    assert values["FINSCOPE_ALLOWED_ORIGINS"] == "https://finscope.studio"
    assert values["FINSCOPE_COOKIE_SECURE"] == "true"
    assert values["CELERY_LLM_CONCURRENCY"] == "4"
    assert values["CELERY_MARKET_CONCURRENCY"] == "1"


def test_backend_default_trial_quota(compose):
    assert "FINSCOPE_DEFAULT_TRIAL_BRIEF_QUOTA=5" in _read(".env.prod.example").splitlines()
    assert compose["x-backend-env"]["FINSCOPE_DEFAULT_TRIAL_BRIEF_QUOTA"] == "${FINSCOPE_DEFAULT_TRIAL_BRIEF_QUOTA:-5}"
