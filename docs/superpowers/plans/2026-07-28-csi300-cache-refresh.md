# CSI 300 可恢复真实数据刷新 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为已验证的 300 只沪深 300 成分股建立一次性、低并发、可停止和可恢复的真实数据缓存刷新任务，并在完成后只基于 SQLite 运行确定性候选扫描。

**Architecture:** POST 只创建或恢复 SQLite 台账并启动进程内的两个 worker；worker 从持久化台账领取一只股票，复用单股真实刷新逻辑，保存五个领域的真实状态后释放租约。GET 仅读取进度，浏览或轮询绝不调用 Provider 或 LLM；服务重启后由用户 POST 恢复任务。

**Tech Stack:** Python 3、FastAPI、SQLite、现有 Tushare/AKShare/备用数据 Provider、React + TypeScript、TanStack Query。

---

## File structure

- Create: `src/finscope/services/csi300_cache_refresh.py` — 领取台账、2 worker、逐只刷新与聚合状态。
- Modify: `src/finscope/services/actions.py` — 创建/恢复/停止任务的显式 POST 适配器，以及供 batch 使用的非自选股刷新入口。
- Modify: `src/finscope/api/routers/actions.py` — POST 启动、恢复、停止端点。
- Modify: `src/finscope/api/routers/operations.py` — GET 运行状态和已完成项目统计端点。
- Modify: `src/finscope/api/schemas/actions.py` and `src/finscope/api/schemas/operations.py` — API DTO。
- Modify: `web/src/api/actions.ts`, `web/src/api/operations.ts`, `web/src/types/api.ts`, `web/src/api/parsers.ts` — 类型安全 API adapter。
- Modify: `web/src/features/overview/OverviewPage.tsx` — 明确按钮、进度、继续/停止与轮询；不在页面加载时刷新数据。
- Create/modify tests in `tests/services/`, `tests/api/`, `web/src/features/overview/`。

### Task 1: Refresh worker contract

**Files:**
- Create: `tests/services/test_csi300_cache_refresh.py`
- Create: `src/finscope/services/csi300_cache_refresh.py`

- [ ] **Step 1: Write failing tests**

```python
def test_worker_claims_each_item_once_and_persists_partial_result(repository, members):
    run = repository.create_csi300_cache_refresh_run(...)
    refresher = Csi300CacheRefreshService(repository, refresh_one=failing_financial_refresh)
    refresher.run_until_idle(run.run_id, worker_count=2)
    item = repository.list_csi300_cache_refresh_items(run.run_id)[0]
    assert item.status == "partial"
    assert item.daily_state == "succeeded"
    assert item.financial_state == "failed"
    assert item.scorecard_recalculated is True

def test_worker_never_calls_llm_and_can_resume_stopped_run(...):
    ...
```

- [ ] **Step 2: Run tests and confirm RED**

Run: `python -m pytest tests/services/test_csi300_cache_refresh.py -q`

Expected: import failure for `Csi300CacheRefreshService`.

- [ ] **Step 3: Implement minimal worker**

```python
class Csi300CacheRefreshService:
    def run_until_idle(self, run_id: str, *, worker_count: int = 2) -> Csi300CacheRefreshRun:
        # Start exactly worker_count bounded worker loops; each loop repeatedly
        # claims one SQLite item, calls only the supplied deterministic refresh,
        # then records terminal per-domain states.
        ...
```

The worker must use the ledger’s `claim_next...`, `finish...`, and `complete...` APIs; map request failures to safe error codes; preserve partial writes; never construct an LLM workflow; and complete only when no claimable item remains.

- [ ] **Step 4: Run worker tests and confirm GREEN**

Run: `python -m pytest tests/services/test_csi300_cache_refresh.py tests/storage/test_csi300_cache_refresh_ledger.py -q`

Expected: PASS.

### Task 2: Explicit action service and API

**Files:**
- Modify: `tests/api/test_actions.py`
- Create: `tests/api/test_csi300_cache_refresh.py`
- Modify: `src/finscope/services/actions.py`
- Modify: `src/finscope/api/routers/actions.py`
- Modify: `src/finscope/api/routers/operations.py`
- Modify: `src/finscope/api/schemas/actions.py`
- Modify: `src/finscope/api/schemas/operations.py`

- [ ] **Step 1: Write failing API tests**

```python
def test_post_csi300_refresh_creates_or_returns_one_durable_run(api_client):
    response = api_client.post('/api/v1/csi300/cache-refresh')
    assert response.status_code == 200
    assert response.json()['data']['details']['run_id']

def test_get_csi300_refresh_status_is_read_only(api_client, monkeypatch):
    monkeypatch.setattr(ActionService, 'refresh_stock', fail_if_called)
    assert api_client.get('/api/v1/operations/csi300/cache-refresh/latest').status_code == 200
```

- [ ] **Step 2: Run API tests and confirm RED**

Run: `python -m pytest tests/api/test_csi300_cache_refresh.py -q`

Expected: 404 or missing adapter method.

- [ ] **Step 3: Implement explicit endpoints**

`POST /csi300/cache-refresh`, `POST /csi300/cache-refresh/{run_id}/resume`, and `POST /csi300/cache-refresh/{run_id}/stop` are the only endpoints allowed to create external-data work. `GET /operations/csi300/cache-refresh/latest` returns the persisted run and counts only. Validate a complete, source-audited 300-member directory before a run; refuse with a stable error code if no Tushare token exists; run the scanner only after all workers have reached a terminal state.

- [ ] **Step 4: Run API tests and confirm GREEN**

Run: `python -m pytest tests/api/test_csi300_cache_refresh.py tests/api/test_actions.py tests/api/test_operations.py -q`

Expected: PASS.

### Task 3: Front-end operation controls

**Files:**
- Create: `web/src/features/overview/csi300RefreshPresentation.ts`
- Create: `web/src/features/overview/csi300RefreshPresentation.test.ts`
- Modify: `web/src/api/actions.ts`
- Modify: `web/src/api/operations.ts`
- Modify: `web/src/types/api.ts`
- Modify: `web/src/api/parsers.ts`
- Modify: `web/src/features/overview/OverviewPage.tsx`
- Modify: `web/src/features/overview/overview.test.tsx`

- [ ] **Step 1: Write failing front-end tests**

```tsx
it('does not refresh CSI 300 data while loading the overview', async () => {
  render(<OverviewPage />)
  expect(refreshCsi300Cache).not.toHaveBeenCalled()
})

it('starts a refresh only after the user clicks the explicit button', async () => {
  render(<OverviewPage />)
  await userEvent.click(screen.getByRole('button', { name: '刷新沪深 300 数据' }))
  expect(refreshCsi300Cache).toHaveBeenCalledOnce()
})
```

- [ ] **Step 2: Run test and confirm RED**

Run: `npm test -- --run src/features/overview/overview.test.tsx`

Expected: missing API adapter/control.

- [ ] **Step 3: Implement UI**

Render source-audited progress as “已完成／总数、成功、部分完成、失败、跳过”；运行时只以短轮询读取状态，终态停止轮询。操作区提供“刷新沪深 300 数据”“继续任务”“停止任务”，并清晰标出“真实数据缓存刷新，不调用 LLM”。每个失败状态显示后端中文错误提示，不用 demo 替代。

- [ ] **Step 4: Run front-end tests and build**

Run: `npm test -- --run src/features/overview/overview.test.tsx && npm run build`

Expected: tests and production build PASS.

### Task 4: End-to-end acceptance

**Files:**
- Modify: `docs/architecture_optimization_plan.md` only if its declared capability matrix needs an accurate status update.

- [ ] **Step 1: Run backend regression suite**

Run: `python -m pytest tests/services/test_csi300_scan.py tests/services/test_csi300_cache_refresh.py tests/storage/test_csi300_cache_refresh_ledger.py tests/api/test_csi300_cache_refresh.py -q`

Expected: PASS.

- [ ] **Step 2: Perform a controlled real smoke test**

Run a deliberately stopped/resumed run against the configured data sources. Confirm that the directory has exactly 300 members, no LLM request occurs, one item records domain statuses, and GET status causes no provider calls.

- [ ] **Step 3: Verify completion rules**

Confirm the final scan only labels “强烈关注” where score >= 80, coverage >= 80%, and no hard-risk flag. If none qualify, report zero rather than inventing candidates.

