# P5 Deployment and Operations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` task-by-task, with spec and code-quality review before completion.

**Goal:** Deliver FinScope as a safe single-node deployment package: web and scheduler run separately against one persisted SQLite volume, no image contains credentials or data, and operators have clear startup, backup, recovery and limitation guidance.

**Architecture:** Docker Compose starts a Streamlit web service and the P4 standalone scheduler as separate containers sharing a named SQLite volume. Configuration is injected only at runtime through an ignored `.env`; default deployment stays offline/LLM-disabled. An operations command performs local schema/task/cache health checks without fetching providers or invoking LLM.

**Tech Stack:** Docker, Docker Compose, Python 3.11, Streamlit, APScheduler, SQLite, pytest.

---

### Task 1: Container and Compose artifacts

**Files:**
- Create: `Dockerfile`
- Create: `docker-compose.yml`
- Create: `.dockerignore`
- Create: `.env.example`
- Test: `tests/test_p5_deployment_artifacts.py`

- [ ] Write tests that parse artifacts and enforce: Python slim base, non-root runtime user, no `.env`/`data` copied into image, web and scheduler are separate services, shared persistent volume, explicit runtime database path, web healthcheck, no secret values in artifacts, and scheduler executes the P4 CLI.
- [ ] Run RED.
- [ ] Add minimal reproducible artifacts. Default Compose must keep LLM disabled and never embed Tushare/LLM keys.
- [ ] Run artifact tests. If Docker is installed, run `docker compose config`; otherwise record the limitation and still validate YAML/content tests.

### Task 2: Local operations health command and documentation

**Files:**
- Modify: `src/finscope/cli.py`
- Create: `docs/deployment_operations.md`
- Modify: `README.md` (or create one if absent)
- Test: `tests/test_p5_operations.py`

- [ ] Write failing tests for an offline `python -m finscope.cli health` command that reports schema readiness, cache record count, latest cache time, latest scheduled run and safe state without providers/LLM/secrets.
- [ ] Implement the command and documentation: first run, Compose start/stop, scheduler status, backup/restore SQLite volume, upgrade/migration, offline default, key configuration, stale cache/failed task recovery, and explicit limits (single-node SQLite; no HS300 automation; no auto-trading).
- [ ] Run operations/doc tests.

### Task 3: P5 deployment acceptance

**Files:**
- Test: `tests/test_p5_smoke.py`

- [ ] Run artifact/health tests and P4 regression tests with local pytest temp directory.
- [ ] Run `docker compose config` if the executable is available; do not build/pull images if Docker is unavailable or would require external state.
- [ ] Run health command against the local SQLite database and confirm it causes no network/LLM activity.
- [ ] Run `python -m pytest -q`, compileall and pip check for final release evidence.
