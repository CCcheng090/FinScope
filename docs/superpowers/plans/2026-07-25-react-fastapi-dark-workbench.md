# FinScope React + FastAPI Dark Workbench Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Every task requires an implementer, a spec-compliance review, and a code-quality review before the next dependent task.

**Goal:** Deliver the approved dark React research workbench and FastAPI API without changing FinScope's deterministic research, risk, data, or audit rules.

**Architecture:** FastAPI is a new adapter layer over the existing `SQLiteRepository` and established explicit action services. Read routes construct DTOs only from persisted cache and frozen archive data; provider refreshes, cache scans, and LLM research are POST-only. A Vite React/TypeScript client consumes those contracts through separate query and mutation functions, using approved dark design tokens and never deriving ratings or risks locally.

**Tech Stack:** Python 3.11+, FastAPI, Pydantic v2, Uvicorn, SQLite, pytest, React 18, TypeScript, Vite, TanStack Query, Vitest, Testing Library, MSW, Playwright.

---

## Shared safety rules

- Do not import `app.py` from FastAPI. Its Streamlit render path seeds defaults, can write event state, and may choose demo data.
- Every GET must call only repository read methods or pure mapping helpers. It must not call a provider, LLM, scan function, scoring pipeline, scheduler, `ensure_default_watchlist`, or `ensure_stock_directory`.
- POST refresh never invokes research. POST research persists only after existing structured-output and frozen-source checks pass.
- API response DTOs must not expose `.env` values, filesystem paths, raw provider errors, prompts, or agent internal reasoning.
- Existing Streamlit behavior remains in place until the new route acceptance suite is green.
- The repository is not a Git checkout. Do not create a worktree or claim commits. Use the current workspace and report modified paths.

### Task 1: API foundation and zero-side-effect enforcement

**Files:**
- Modify: `pyproject.toml`
- Modify: `requirements.txt`
- Create: `src/finscope/api/__init__.py`
- Create: `src/finscope/api/main.py`
- Create: `src/finscope/api/deps.py`
- Create: `src/finscope/api/schemas/common.py`
- Create: `src/finscope/api/routers/operations.py`
- Create: `tests/api/conftest.py`
- Create: `tests/api/test_api_foundation.py`
- Create: `tests/api/test_get_no_side_effects.py`

- [ ] **Step 1: Write failing FastAPI contract tests.**

```python
def test_health_is_safe_and_does_not_expose_database_path(client):
    payload = client.get('/api/v1/operations/health').json()
    assert payload['status'] in {'ok', 'degraded'}
    assert 'database_path' not in str(payload)

def test_get_request_never_calls_provider_or_llm(client, monkeypatch):
    monkeypatch.setattr('finscope.data.tushare.TushareDataProvider.fetch_daily_bars', fail_if_called)
    monkeypatch.setattr('finscope.graph.live.LiveResearchWorkflow.invoke', fail_if_called)
    response = client.get('/api/v1/operations/health')
    assert response.status_code == 200
```

- [ ] **Step 2: Run the focused tests and observe the expected red state.**

Run: `python -m pytest tests/api/test_api_foundation.py tests/api/test_get_no_side_effects.py -q --basetemp .test-tmp\api-foundation -p no:cacheprovider`

Expected: import/route failure because no FastAPI application exists.

- [ ] **Step 3: Add compatible dependencies and the smallest application shell.**

Add `fastapi>=0.115,<1` and `uvicorn[standard]>=0.30,<1` to runtime requirements and `httpx>=0.28,<1` to development requirements. `create_app(settings: Settings | None = None, repository: SQLiteRepository | None = None)` registers `/api/v1`, a safe error envelope, CORS restricted to local Vite origins, no-store response headers, and a synchronous dependency that creates repository instances from `Settings` without provider or LLM construction. `GET /api/v1/operations/health` calls only `build_local_health_report`, maps it into a DTO, and omits local paths.

- [ ] **Step 4: Run the focused tests and verify green.**

Run: `python -m pytest tests/api/test_api_foundation.py tests/api/test_get_no_side_effects.py -q --basetemp .test-tmp\api-foundation-green -p no:cacheprovider`

Expected: all tests pass; the sentinels are unused.

- [ ] **Step 5: Perform task review.**

Spec reviewer checks that `GET /health` is SQLite-only and returns no secret/path. Quality reviewer checks dependency injection, error sanitization, typing, and no accidental import of `app.py`.

### Task 2: Read-only overview, candidates, stocks, workbench, and frozen archive API

**Files:**
- Create: `src/finscope/api/schemas/overview.py`
- Create: `src/finscope/api/schemas/stocks.py`
- Create: `src/finscope/api/schemas/research.py`
- Create: `src/finscope/api/schemas/notifications.py`
- Create: `src/finscope/api/services/read_models.py`
- Create: `src/finscope/api/routers/overview.py`
- Create: `src/finscope/api/routers/stocks.py`
- Create: `src/finscope/api/routers/research.py`
- Create: `src/finscope/api/routers/notifications.py`
- Modify: `src/finscope/api/main.py`
- Create: `tests/api/test_overview.py`
- Create: `tests/api/test_stocks.py`
- Create: `tests/api/test_research.py`
- Create: `tests/api/test_archive_freeze.py`

- [ ] **Step 1: Write failing behavior tests using a temporary SQLite repository.**

```python
def test_overview_labels_cache_scope_and_csi300_as_uncovered(client, seeded_repository):
    response = client.get('/api/v1/overview')
    assert response.status_code == 200
    assert response.json()['scan_scope']['label'] == '已启用自选股真实缓存'
    assert response.json()['csi300_scan']['status'] == '未接通'

def test_workbench_reads_cached_facts_without_provider(client, seeded_repository, monkeypatch):
    monkeypatch.setattr('finscope.services.sync.SyncService.sync_daily_bars', fail_if_called)
    payload = client.get('/api/v1/stocks/600519.SH/workbench').json()
    assert payload['quote']['origin'] in {'real_cache', 'unavailable'}
    assert payload['scorecard']['coverage_percent'] == 80

def test_archive_returns_frozen_snapshot_not_current_scorecard(client, seeded_repository):
    payload = client.get('/api/v1/research-runs/frozen-run').json()
    assert payload['snapshot']['scorecard_id'] == 'frozen-card'
    assert payload['snapshot']['sources'][0]['source_id'] == 'frozen-source'
```

- [ ] **Step 2: Verify the tests are red.**

Run: `python -m pytest tests/api/test_overview.py tests/api/test_stocks.py tests/api/test_research.py tests/api/test_archive_freeze.py -q --basetemp .test-tmp\api-reads-red -p no:cacheprovider`

Expected: 404 or missing-router failures.

- [ ] **Step 3: Implement pure read-model mappers and register GET routes.**

Implement exactly these routes: overview, stock directory/watchlist search, one workbench, archive list/detail, notifications list, and latest scan. Compute MA5/20/60 only from already cached daily bars. Use the existing `ArchivedResearchRun.snapshot_state`/frozen snapshot for reports. Return `source_status`, gaps, verified penalties, and the qualified risk wording; do not invent a zero-risk state from a missing record. Empty database returns documented empty/unavailable DTO states, never demo records.

- [ ] **Step 4: Verify focused read tests and database immutability.**

Run: `python -m pytest tests/api/test_overview.py tests/api/test_stocks.py tests/api/test_research.py tests/api/test_archive_freeze.py tests/api/test_get_no_side_effects.py -q --basetemp .test-tmp\api-reads-green -p no:cacheprovider`

Expected: all green; row counts and source snapshots remain unchanged across repeated GETs.

- [ ] **Step 5: Perform task review.**

Spec reviewer verifies all required read pages/fields and frozen-archive rules. Quality reviewer checks DTO boundaries, explicit missing/verified wording, query validation, and no provider/LLM imports in read-model code.

### Task 3: React dark application shell and read-only overview

**Files:**
- Create: `web/package.json`
- Create: `web/vite.config.ts`
- Create: `web/tsconfig.json`
- Create: `web/index.html`
- Create: `web/src/main.tsx`
- Create: `web/src/App.tsx`
- Create: `web/src/api/client.ts`
- Create: `web/src/api/overview.ts`
- Create: `web/src/types/api.ts`
- Create: `web/src/styles/tokens.css`
- Create: `web/src/styles/globals.css`
- Create: `web/src/components/layout/AppShell.tsx`
- Create: `web/src/components/layout/PrimaryNav.tsx`
- Create: `web/src/components/ui/StatusBadge.tsx`
- Create: `web/src/components/ui/DataState.tsx`
- Create: `web/src/features/overview/OverviewPage.tsx`
- Create: `web/src/features/overview/overview.test.tsx`

- [ ] **Step 1: Write failing frontend tests for the approved visual and data boundaries.**

```tsx
it('shows the actual cache scope and keeps CSI 300 explicitly uncovered', async () => {
  render(<OverviewPage />)
  expect(await screen.findByText('已启用自选股真实缓存')).toBeVisible()
  expect(screen.getByText('尚未接通')).toBeVisible()
})

it('uses GET only while loading the overview', async () => {
  render(<OverviewPage />)
  await screen.findByRole('heading', { name: '今日候选' })
  expect(server.requests()).toEqual([{ method: 'GET', path: '/api/v1/overview' }])
})
```

- [ ] **Step 2: Run tests and observe red.**

Run: `npm --prefix web run test -- --run src/features/overview/overview.test.tsx`

Expected: package/script/component missing.

- [ ] **Step 3: Scaffold configuration and implement the minimal shell.**

Use React, TypeScript, React Router, TanStack Query, Vitest, Testing Library, and MSW. Add approved CSS tokens centrally, compact icon/label navigation, a responsive secondary navigation collapse, and accessible focus styles. `OverviewPage` fetches only `GET /api/v1/overview`; it renders scan scope, CSI 300 unavailable status, candidates, rating/coverage/risk/change reasons, timestamps/gaps, task status, and unread notification summary. Do not add any mutation button in this task.

- [ ] **Step 4: Verify frontend focused tests, typecheck, lint, and build.**

Run: `npm --prefix web run test -- --run src/features/overview/overview.test.tsx && npm --prefix web run typecheck && npm --prefix web run lint && npm --prefix web run build`

Expected: all commands succeed.

- [ ] **Step 5: Perform task review.**

Spec reviewer compares labels, status semantics, dark tokens, and no-trading boundary. Quality reviewer checks fetch abstraction, accessibility, overflow behavior, and no React-side scoring/risk computation.

### Task 4: Workbench and research archive React read paths

**Files:**
- Create: `web/src/api/stocks.ts`
- Create: `web/src/api/research.ts`
- Create: `web/src/features/workbench/WorkbenchPage.tsx`
- Create: `web/src/features/workbench/PriceChart.tsx`
- Create: `web/src/features/workbench/workbench.test.tsx`
- Create: `web/src/features/research/ResearchArchivePage.tsx`
- Create: `web/src/features/research/ResearchRunDetail.tsx`
- Create: `web/src/features/research/research.test.tsx`
- Modify: `web/src/App.tsx`
- Modify: `web/src/types/api.ts`

- [ ] **Step 1: Write failing component tests.**

```tsx
it('renders verified fuse wording without converting it to no risk', async () => {
  render(<WorkbenchPage />)
  expect(await screen.findByText(/未发现已验证熔断项，不代表全部风险已核查/)).toBeVisible()
})

it('renders an archived report from its frozen scorecard snapshot', async () => {
  render(<ResearchArchivePage />)
  expect(await screen.findByText('冻结快照可用')).toBeVisible()
  expect(screen.getByText('Prompt 版本')).toBeVisible()
})
```

- [ ] **Step 2: Run the tests and observe red.**

Run: `npm --prefix web run test -- --run src/features/workbench/workbench.test.tsx src/features/research/research.test.tsx`

Expected: feature components do not exist.

- [ ] **Step 3: Implement display-only research views.**

Workbench uses the cached-bars GET contract to draw price/MA/volume, source statuses, financial/industry/valuation facts, positive evidence and Bear counterexamples. Archive renders manager/Bull/Bear/specialist output as final auditable results, never chain-of-thought. Detail receives its scorecard and sources from the archived frozen DTO. Markdown export is generated client-side from the frozen DTO and labels unavailable snapshots correctly.

- [ ] **Step 4: Verify frontend test/type/build gates.**

Run: `npm --prefix web run test -- --run src/features/workbench/workbench.test.tsx src/features/research/research.test.tsx && npm --prefix web run typecheck && npm --prefix web run build`

Expected: all pass.

- [ ] **Step 5: Perform task review.**

Spec reviewer checks complete page content, audit chronology, data-gap labels, and no trading/chain-of-thought leakage. Quality reviewer checks chart accessibility, responsive layout, export safety, and stable error/empty states.

### Task 5: Explicit actions, watchlist, operations, and notifications

**Files:**
- Create: `src/finscope/api/schemas/actions.py`
- Create: `src/finscope/api/services/actions.py`
- Create: `src/finscope/api/routers/actions.py`
- Modify: `src/finscope/api/main.py`
- Create: `tests/api/test_actions.py`
- Create: `tests/api/test_notifications.py`
- Create: `web/src/api/actions.ts`
- Create: `web/src/api/notifications.ts`
- Create: `web/src/features/watchlist/WatchlistPage.tsx`
- Create: `web/src/features/operations/OperationsPage.tsx`
- Create: `web/src/components/ui/ActionButton.tsx`
- Create: `web/src/features/actions/actions.test.tsx`
- Modify: `web/src/App.tsx`

- [ ] **Step 1: Write failing action boundary tests.**

```python
def test_cache_scan_post_uses_only_sqlite(client, monkeypatch):
    monkeypatch.setattr('finscope.data.tushare.TushareDataProvider.fetch_daily_bars', fail_if_called)
    assert client.post('/api/v1/scans/cache').status_code == 200

def test_research_post_is_the_only_route_allowed_to_invoke_llm(client, monkeypatch):
    workflow = RecordingWorkflow()
    override_workflow(client, workflow)
    assert client.get('/api/v1/stocks/600519.SH/workbench').status_code == 200
    assert workflow.calls == 0
    client.post('/api/v1/stocks/600519.SH/research-runs')
    assert workflow.calls == 1
```

```tsx
it('does not send a refresh or research POST until the user explicitly clicks', async () => {
  render(<WorkbenchPage />)
  await screen.findByRole('button', { name: '强制刷新数据' })
  expect(server.mutations()).toHaveLength(0)
  await userEvent.click(screen.getByRole('button', { name: '强制刷新数据' }))
  expect(server.mutations()).toContainEqual({ method: 'POST', path: '/api/v1/stocks/600519.SH/refresh' })
})
```

- [ ] **Step 2: Run API and frontend action tests; observe red.**

Run: `python -m pytest tests/api/test_actions.py tests/api/test_notifications.py -q --basetemp .test-tmp\api-actions-red -p no:cacheprovider; npm --prefix web run test -- --run src/features/actions/actions.test.tsx`

Expected: missing mutation routes/components.

- [ ] **Step 3: Implement safe explicit action adapters and UI.**

Cache scan calls `run_scheduled_cache_scan` with the existing manual watchlist cache scope only. Refresh composes the existing explicit sync/financial/market refresh services and returns a safe outcome; it does not run LLM. Research builds the existing frozen scorecard context, invokes the configured `LiveResearchWorkflow`, and persists only a validated result. Notification read operations are idempotent. The React UI exposes these only in buttons with pending/success/error feedback and invalidates only affected read queries after successful mutations.

- [ ] **Step 4: Verify focused action gates.**

Run: `python -m pytest tests/api/test_actions.py tests/api/test_notifications.py tests/api/test_get_no_side_effects.py -q --basetemp .test-tmp\api-actions-green -p no:cacheprovider && npm --prefix web run test -- --run src/features/actions/actions.test.tsx && npm --prefix web run typecheck && npm --prefix web run build`

Expected: all pass; provider/LLM sentinels prove the action separation.

- [ ] **Step 5: Perform task review.**

Spec reviewer checks every explicit-action business boundary and all task/notification states. Quality reviewer checks async/pending handling, idempotency, safe error messages, and query invalidation.

### Task 6: Integration, visual acceptance, documentation, and parallel handoff

**Files:**
- Create: `web/playwright.config.ts`
- Create: `web/e2e/navigation-and-actions.spec.ts`
- Create: `docs/react_fastapi_runbook.md`
- Modify: `README.md` if present; otherwise Create: `docs/react_fastapi_quickstart.md`
- Modify: `docker-compose.yml` only if an existing deployment file can add services without changing scheduler/network safety; otherwise document local startup only.

- [ ] **Step 1: Write failing end-to-end tests.**

```ts
test('reload and navigation make no action requests', async ({ page }) => {
  const mutations: string[] = []
  page.on('request', request => {
    if (request.method() !== 'GET') mutations.push(request.url())
  })
  await page.goto('/')
  await page.getByRole('link', { name: '研究工作台' }).click()
  await page.reload()
  expect(mutations).toEqual([])
})

test('narrow viewport preserves codes and semantic risk text', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/stocks/600519.SH')
  await expect(page.getByText('600519.SH')).toBeVisible()
  await expect(page.getByText(/不代表全部风险已核查/)).toBeVisible()
})
```

- [ ] **Step 2: Run Playwright and observe red.**

Run: `npm --prefix web run test:e2e`

Expected: test server/config missing or navigation assertions fail.

- [ ] **Step 3: Configure controlled integration fixtures, E2E, and local run documentation.**

Start FastAPI with an explicit local database path and React with `VITE_API_BASE_URL`. The runbook documents independent terminal commands, CORS origin, test commands, and confirms that only POST actions can touch providers/LLM. Do not document keys or copy `.env` content. Keep the existing Streamlit command as legacy fallback during migration.

- [ ] **Step 4: Run final verification.**

Run:

```powershell
python -m pytest tests/api -q --basetemp .test-tmp\api-final -p no:cacheprovider
python -m pytest -q --basetemp .test-tmp\legacy-final -p no:cacheprovider
python -m compileall -q src app.py tests
python -m pip check
npm --prefix web run test -- --run
npm --prefix web run typecheck
npm --prefix web run lint
npm --prefix web run build
npm --prefix web run test:e2e
```

Expected: all green. If the legacy suite cannot use the workspace temp directory, document the environmental permission failure distinctly from code failures.

- [ ] **Step 5: Perform final reviews.**

Spec reviewer audits every section of `docs/superpowers/specs/2026-07-25-react-fastapi-dark-workbench-design.md`. Quality reviewer independently checks API security, side-effect boundaries, visual/accessibility behavior, package lock files, and production run instructions.

## Plan self-review

- Coverage: API, React pages, action boundaries, dark theme, frozen archive, scan/notification/task UI, responsive behavior, and all explicit non-trading constraints map to Tasks 1-6.
- No placeholders: every task has exact files, a red test, command, minimal implementation behavior, green command, and review gate.
- Type consistency: API DTOs are the only boundary between repository models and React; frontend types derive from those DTO contracts, and mutations are separated from query functions.
- Scope: Streamlit remains in place, CSI 300 automatic scanning remains explicitly unavailable, and no provider priority/risk/scoring logic is altered.

