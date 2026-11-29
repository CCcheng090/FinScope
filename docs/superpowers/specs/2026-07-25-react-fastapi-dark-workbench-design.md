# FinScope React + FastAPI Dark Workbench Design

**Status:** Approved by the user on 2026-07-25

## Goal

Replace the Streamlit presentation layer with a dark React research workbench backed by FastAPI while preserving the existing SQLite data, deterministic scoring, coverage caps, hard-risk fuse, cached scan, scheduler, multi-agent research, and frozen archive behavior.

## Product Boundary

FinScope is an A-share research aid, not a trading terminal. The new UI must not show buy/sell instructions, target prices, position advice, automated trading controls, deterministic price forecasts, or agent chain-of-thought. LLM output may explain frozen evidence but may not change score, rating, coverage, penalties, or hard-risk status.

Missing evidence is always explicit. "No verified hard-risk trigger found" is not rendered as "no risk". Demo data is never mixed into a real-data report. Old reports render their frozen scorecard and source snapshot and are never backfilled with current data.

## Visual System

The approved direction is **Quiet Research Dark**.

- Page background: near black `#090B0F`.
- Primary panel: `#11151B`; raised panel: `#151A21`.
- Primary text: `#F1F4F8`; muted text: `#939AA7`; border: `#272D36`.
- Research/information: indigo `#819CFF`.
- Verified positive fact: green `#72C962`.
- Watch/data gap: amber `#E9B75C`.
- Verified risk/fuse: red `#FA6969`.
- Uncovered/unavailable: neutral gray-blue.
- Card radius is 6-8px. Shadows only establish hierarchy. No glassmorphism, glow decoration, large gradients, marketing hero, or oversized display type.
- Desktop uses a compact icon rail, secondary navigation, dense main workspace, and optional task/notification drawer. Narrow screens collapse secondary navigation and stack panels without truncating codes, dates, labels, or percentages.

## Information Architecture

Primary navigation:

1. 今日候选
2. 研究工作台
3. 研究简报
4. 自选股
5. 系统与任务

### 今日候选

Shows the latest cache-only scan, explicitly labels its scope as "已启用自选股真实缓存", labels CSI 300 full scanning as "尚未接通", and shows new candidates, rating changes, verified fuses, unread notifications, candidate rows, data timestamps, data gaps, and latest task outcome/reasons.

### 单股研究工作台

Shows identity, cached quote timestamp, frozen deterministic scorecard, scoring style, coverage, verified risk status, penalty and uncovered checks, cached daily bars with MA5/MA20/MA60 and volume, financial/industry/valuation facts, positive evidence, counter-evidence, announcements/news, source provenance, and explicit actions for data refresh and research generation.

### 结构化研究简报 / 历史归档

Shows final research conclusion, frozen deterministic boundary, Manager disagreements and verification items, Bull evidence, Bear counterexamples/failure conditions, specialist verifiable conclusions, per-claim sources, archive list, generated time, model, prompt version, frozen scorecard/source snapshot, Markdown export, and unavailable-snapshot warnings.

### 自选股

Uses the local security directory for code/name search and watchlist maintenance. Viewing and searching are local reads. Updating the security directory or external facts is an explicit action.

### 系统与任务

Shows local health, data coverage, latest sync, scan ledger, notification inbox, scheduler state, provider/LLM configuration state without secrets, and explicit action controls. It must not imply that CSI 300 scanning is available.

## Architecture

```text
React (Vite + TypeScript)
  GET queries: read-only UI resources
  POST mutations: explicit user actions only
        |
FastAPI /api/v1
  Pydantic response DTOs
  read-model services with no providers/LLM/writes
  action services that explicitly invoke existing workflows
        |
Existing FinScope Python domain
  SQLiteRepository
  deterministic scoring and risk
  cached scan and Scheduler
  provider refresh services
  LangGraph research workflow
  frozen research archive
```

FastAPI does not import or execute the Streamlit application. The Streamlit entry point currently performs initialization, fallback, and writes during rendering, so API reads must compose directly from repository methods and pure presenters.

## API Contract

Read-only endpoints:

- `GET /api/v1/overview`
- `GET /api/v1/stocks`
- `GET /api/v1/stocks/{ts_code}/workbench`
- `GET /api/v1/research-runs`
- `GET /api/v1/research-runs/{run_id}`
- `GET /api/v1/notifications`
- `GET /api/v1/operations/health`
- `GET /api/v1/operations/scans/latest`

Explicit mutation endpoints:

- `POST /api/v1/scans/cache`
- `POST /api/v1/stocks/{ts_code}/refresh`
- `POST /api/v1/stocks/{ts_code}/research-runs`
- `POST /api/v1/notifications/{notification_id}/read`
- `POST /api/v1/notifications/read-all`

Every GET is side-effect-free: it does not write SQLite, seed defaults, access a provider, call an LLM, or run scoring. Navigation, browser refresh, query refetching, and archive polling therefore remain safe. Mutation endpoints return stable public error codes and never expose raw provider errors, prompts, credentials, local database paths, or chain-of-thought.

## Data Flow

- Page load: React query -> FastAPI GET -> SQLite/frozen archive read -> DTO.
- Cache scan: user POST -> existing cached scan service -> SQLite ledger/scorecards/notifications -> result DTO.
- Forced refresh: user POST -> existing provider services -> validated SQLite persistence -> result DTO; it never automatically invokes LLM research.
- Research generation: user POST -> frozen context builder -> LangGraph -> output validation -> frozen archive persistence -> run DTO.
- Archive view/export: GET frozen run -> render/export the stored snapshot only.

## Error and State Model

Every page supports loading, empty, stale, partial coverage, source unavailable, action pending, action failed, and success states. Error responses use a stable `error.code`, safe Chinese `message`, `retryable`, and optional field details. Failed actions preserve prior cached data and archives. Buttons are disabled while their own mutation is pending, but navigation remains available.

## Testing and Acceptance

- Backend contract tests use a temporary SQLite repository and dependency overrides.
- GET side-effect tests compare database contents before/after and inject provider/LLM sentinels that must remain unused.
- Mutation tests prove only the corresponding explicit POST reaches provider, scan, or LLM dependencies.
- Archive tests prove frozen scorecards/sources are returned unchanged.
- Frontend unit tests cover semantic status rendering, query/mutation separation, missing-data wording, and action feedback.
- Playwright verifies desktop and narrow layouts, no text overlap, page navigation, no accidental POST/provider/LLM on load, and functional explicit actions against a controlled API.
- Existing Python suite remains green; Streamlit remains available during migration until React acceptance passes.

## Delivery Sequence

1. FastAPI application shell, DTOs, repository injection, read-only overview and no-side-effect contract.
2. React dark application shell and overview page.
3. Workbench and research archive read paths.
4. Watchlist, operations, notifications, and explicit mutations.
5. Integration, responsive/visual QA, documentation, and parallel-run handoff.

