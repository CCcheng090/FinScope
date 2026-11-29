# P4 Scheduled Cache Scan Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` task-by-task. Every task requires specification review and code-quality review before dependent work proceeds.

**Goal:** Reliably schedule the existing SQLite-only self-selected-stock scan at 18:00 Asia/Shanghai on weekdays, with idempotent notifications, durable run state and an honest UI status—without automatic LLM calls, remote data fetching, or false claims of full HS300 coverage.

**Architecture:** A repository-backed job ledger atomically claims one cache scan per scope/style/trading date. A standalone scheduler/CLI process invokes the existing cache scanner only after cache-freshness validation, persists succeeded/skipped/failed states, and derives stable notification de-duplication keys. Streamlit only reads task state and can manually trigger the same runner; it never starts a scheduler in a user session.

**Tech Stack:** Python 3.11+, APScheduler, SQLite, Streamlit, pytest.

---

### Task 1: Durable scan ledger and idempotent notifications

**Files:**
- Modify: `src/finscope/storage/sqlite.py`
- Modify: `src/finscope/storage/__init__.py`
- Test: `tests/test_p4_scan_ledger.py`

- [ ] Write failing tests for atomic job claiming, same-date retry behavior, stored safe status/error code, and stable notification de-duplication for candidate/rating-change/hard-risk notifications.
- [ ] Run the new tests and observe RED.
- [ ] Add a `scheduled_scan_runs` table plus repository models/APIs. A job is keyed by scope/style/trading date; only one caller can claim a running job, completed jobs are not duplicated, failed/skipped jobs are visible and retry-safe.
- [ ] Add nullable `dedupe_key` to notifications via safe migration and a unique index for non-null keys. Preserve legacy notifications without keys.
- [ ] Run ledger/storage regressions.

### Task 2: Cache-only runner and standalone scheduler CLI

**Files:**
- Create: `src/finscope/services/scheduled_scan.py`
- Create: `src/finscope/cli.py`
- Modify: `src/finscope/services/research_scan.py`
- Modify: `src/finscope/config.py`
- Test: `tests/test_p4_scheduled_scan.py`

- [ ] Write failing tests proving the runner only reads SQLite/cache scanner inputs (no provider/LLM), skips stale/no-cache data with a safe reason, retries a failed claim, and emits at most one notification per dedupe key.
- [ ] Run RED.
- [ ] Implement the runner using the job ledger. It must scan enabled self-selected stocks only; scope text explicitly says `watchlist_cache`, not HS300. It must not call any provider or LLM.
- [ ] Implement a standalone CLI `python -m finscope.cli scheduler` with an Asia/Shanghai weekday 18:00 APScheduler cron; `--run-once` is explicit for operations testing. Do not start it from Streamlit.
- [ ] Run runner/CLI tests.

### Task 3: UI task status and notification read controls

**Files:**
- Modify: `src/finscope/ui/views.py`
- Modify: `app.py`
- Test: `tests/test_p4_schedule_ui.py`

- [ ] Write failing UI tests for persisted next/last schedule status, skipped/failed reason wording, explicit manual scan reuse of the runner, and single/all notification mark-as-read actions.
- [ ] Run RED.
- [ ] Add pure status rendering and controls that only query SQLite. Explain that automatic scope is cached self-selected stocks and HS300 automation is not connected.
- [ ] Run UI/app regressions; confirm page refresh does not start scheduling, fetch data, or call LLM.

### Task 4: P4 integration acceptance

**Files:**
- Test: `tests/test_p4_end_to_end.py`

- [ ] Write and run end-to-end tests for duplicate run suppression, stale-cache skip, failed-run retry, idempotent notifications, and persisted read state after reopen.
- [ ] Run the full P4 suite, `python -m pytest -q`, `python -m compileall -q src app.py tests`, and `python -m pip check`.
- [ ] Run the real local SQLite cache runner once in explicit `--run-once` mode. It may write its legitimate ledger/notification records but must make no network/LLM requests.
