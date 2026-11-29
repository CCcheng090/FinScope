# 删除沪深 300 目录同步与缓存扫描 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 删除误导性的“同步沪深 300 并扫描缓存”前后端功能，同时保留已有沪深 300 数据的只读展示。

**Architecture:** 移除唯一写入口 `POST /scans/csi300/cache`、其 `ActionService` 方法和 React mutation/API Adapter。概览 DTO 与读取 SQLite 的候选展示不变，因此不删除既有缓存或候选轮播。

**Tech Stack:** Python 3.12、FastAPI、pytest、React 18、TypeScript、TanStack Query、Vitest、Testing Library。

**Workspace note:** 当前目录不是有效 Git 工作区，无法创建 worktree 或提交；只在共享工作区原地修改指定文件。

---

### Task 1: 删除后端写入口

**Files:**
- Modify: `tests/api/test_actions.py`
- Modify: `src/finscope/api/routers/actions.py`
- Modify: `src/finscope/services/actions.py`

- [x] **Step 1: 写失败 API 测试**

将原有成功断言改为路由不存在：

```python
def test_csi300_cache_scan_endpoint_has_been_removed(api_client) -> None:
    response = api_client.post('/api/v1/scans/csi300/cache')

    assert response.status_code == 404
```

从 `SentinelActionService` 移除 `run_csi300_cache_scan()`，并从多操作顺序断言中删除该 POST 与 `csi300_cache_scan` 调用。

- [x] **Step 2: 运行测试并确认按预期失败**

Run:

```powershell
python -m pytest tests/api/test_actions.py::test_csi300_cache_scan_endpoint_has_been_removed -q --basetemp .pytest-tmp-remove-csi300-red
```

Expected: FAIL，因为旧路由仍返回 200。

- [x] **Step 3: 删除路由和服务入口**

从 `src/finscope/api/routers/actions.py` 删除：

```python
@router.post('/scans/csi300/cache', response_model=ApiEnvelope[ActionOutcomeDTO])
def run_csi300_cache_scan(...):
    return _outcome_or_not_found(_actions(request, repository, settings).run_csi300_cache_scan())
```

从 `src/finscope/services/actions.py` 删除 `run_csi300_cache_scan()` 的整个方法。不要修改 `scan_csi300_from_cache`、SQLite 成分股数据或 overview 读取逻辑。

- [x] **Step 4: 运行后端定向回归**

Run:

```powershell
python -m pytest tests/api/test_actions.py -q --basetemp .pytest-tmp-remove-csi300-green
```

Expected: 全部通过，旧 POST 返回 404。

### Task 2: 删除前端入口和 Adapter

**Files:**
- Modify: `web/src/features/overview/overview.test.tsx`
- Modify: `web/src/features/overview/OverviewPage.tsx`
- Modify: `web/src/api/actions.ts`

- [x] **Step 1: 写失败页面测试**

新增：

```tsx
it('does not expose the removed CSI 300 cache scan action', async () => {
  renderOverview()

  await screen.findByText('已启用自选股真实缓存')
  expect(screen.queryByRole('button', { name: '同步沪深 300 并扫描缓存' })).not.toBeInTheDocument()
  expect(requests).toEqual([{ method: 'GET', path: '/api/v1/overview' }])
})
```

移除 MSW 的 CSI 300 POST handler 与原“点击后请求”测试。

- [x] **Step 2: 运行测试并确认按预期失败**

Run:

```powershell
Set-Location web
npm.cmd test -- --run src/features/overview/overview.test.tsx -t "does not expose the removed CSI 300 cache scan action"
```

Expected: FAIL，因为旧按钮仍渲染。

- [x] **Step 3: 删除 React 写链路**

从 `web/src/api/actions.ts` 删除：

```ts
export function runCsi300CacheScan(): Promise<ActionOutcome> {
  return postJson('/scans/csi300/cache', isActionOutcome)
}
```

从 `OverviewPage.tsx` 删除该 import、`csi300Mutation`、按钮和仅属于该 mutation 的消息文案。保留 `Tag` 中的 `overview.csi300_scan.status` 与下方候选轮播/空状态。

- [x] **Step 4: 运行前端定向回归**

Run:

```powershell
Set-Location web
npm.cmd test -- --run src/features/overview/overview.test.tsx src/features/overview/PriorityCandidateCarousel.test.tsx
npm.cmd run typecheck
npm.cmd run lint
```

Expected: 命令全部以退出码 0 完成。

### Task 3: 全量验收与文档状态

**Files:**
- Modify: `docs/superpowers/plans/2026-07-28-remove-csi300-cache-scan.md`

- [x] **Step 1: 运行完整后端回归**

Run:

```powershell
python -m pytest -q --basetemp .pytest-tmp-remove-csi300-full
python -m compileall -q src app.py
```

Expected: pytest 为 0 failures，编译命令退出码 0。

- [x] **Step 2: 运行完整前端回归和生产构建**

Run:

```powershell
Set-Location web
npm.cmd test -- --run --reporter=dot
npm.cmd run build
```

Expected: 前端测试为 0 failures，生产构建退出码 0；单独记录 Vite 已知包体积警告。

- [x] **Step 3: 更新计划勾选状态**

将本计划所有已完成步骤的 `- [ ]` 改为 `- [x]`，并在最终汇报中说明：旧 POST 已删除、既有 SQLite 缓存未被删除、沪深 300 只读展示仍可用。
