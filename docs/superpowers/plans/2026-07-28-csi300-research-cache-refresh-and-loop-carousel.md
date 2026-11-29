# 沪深 300 研究缓存扩充与无缝循环卡片 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建立用户显式触发、SQLite 持久化、后台分批且可恢复的沪深 300 研究缓存扩充任务，并让合格候选在删除自选股卡片后持续无缝循环。

**Architecture:** 从现有 `ActionService.refresh_stock()` 抽取不依赖自选股的单证券真实缓存刷新入口，后台任务只编排冻结的 300 只成员、租约、进度与失败隔离。FastAPI 的 GET 只投影 SQLite，POST 才创建、继续或停止任务；React 轮询只读进度，并使用视觉副本实现两张卡片也可单向无缝循环。

**Tech Stack:** Python 3.12、FastAPI、SQLite、Tushare、AKShare、React 18、TypeScript、TanStack Query、Vitest、pytest。

**Design Spec:** `docs/superpowers/specs/2026-07-28-csi300-research-cache-refresh-and-loop-carousel-design.md`

**Workspace note:** 当前目录没有可用 Git 工作区元数据，无法创建 worktree 或执行提交；所有修改必须保留用户现有文件并在共享工作区原地完成。

---

### Task 1: SQLite 运行与单股任务台账

**Files:**
- Modify: `src/finscope/storage/sqlite.py`
- Modify: `src/finscope/storage/__init__.py`
- Create: `tests/storage/test_csi300_cache_refresh_ledger.py`

- [ ] **Step 1: 写失败测试，固定 300 成员、单活跃任务和安全状态契约**

```python
def test_refresh_run_requires_exactly_300_unique_members(repository, members):
    with pytest.raises(ValueError, match="exactly 300"):
        repository.create_csi300_cache_refresh_run(
            run_id="run-1", members=members[:299], universe_source_id="source",
            universe_snapshot_hash="hash", created_at=NOW,
        )

def test_refresh_ledger_claims_and_finishes_one_item_atomically(repository, members):
    run = repository.create_csi300_cache_refresh_run(
        run_id="run-1", members=members, universe_source_id="source",
        universe_snapshot_hash="hash", created_at=NOW,
    )
    item = repository.claim_next_csi300_cache_refresh_item(
        run.run_id, lease_owner="worker-1", now=NOW, lease_seconds=120,
    )
    repository.finish_csi300_cache_refresh_item(
        run.run_id, item.ts_code, status="partial",
        domain_states={"daily": "available", "financial": "unavailable"},
        scorecard_recalculated=True, error_code="financial_unavailable", completed_at=NOW,
    )
    assert repository.get_csi300_cache_refresh_run(run.run_id).partial_count == 1
```

- [ ] **Step 2: 运行测试并确认因表和方法不存在而失败**

Run: `python -m pytest tests/storage/test_csi300_cache_refresh_ledger.py -q --basetemp .pytest-tmp-csi300-ledger-red`

- [ ] **Step 3: 增加不可变 DTO 和两张表**

```python
@dataclass(frozen=True, slots=True)
class Csi300CacheRefreshRun:
    run_id: str
    status: str
    member_count: int
    succeeded_count: int
    partial_count: int
    failed_count: int
    skipped_count: int
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime
    error_code: str | None

@dataclass(frozen=True, slots=True)
class Csi300CacheRefreshItem:
    run_id: str
    ts_code: str
    name: str
    status: str
    attempt_count: int
    domain_states: dict[str, str]
    scorecard_recalculated: bool
    error_code: str | None
```

表状态必须使用 CHECK 约束；`domain_states_json` 只保存固定领域状态，不保存异常文本。创建、领取、完成、停止、过期租约恢复均使用 `BEGIN IMMEDIATE` 和短事务。

- [ ] **Step 4: 实现并验证仓储方法**

Required methods:

```python
create_csi300_cache_refresh_run(run_id, members, universe_source_id, universe_snapshot_hash, created_at)
get_csi300_cache_refresh_run(run_id)
get_latest_csi300_cache_refresh_run()
list_csi300_cache_refresh_items(run_id)
claim_next_csi300_cache_refresh_item(run_id, lease_owner, now, lease_seconds)
finish_csi300_cache_refresh_item(run_id, ts_code, status, domain_states, scorecard_recalculated, error_code, completed_at)
request_stop_csi300_cache_refresh_run(run_id, stopped_at)
resume_csi300_cache_refresh_run(run_id, resumed_at, stale_before)
complete_csi300_cache_refresh_run(run_id, completed_at)
```

Run: `python -m pytest tests/storage/test_csi300_cache_refresh_ledger.py -q --basetemp .pytest-tmp-csi300-ledger-green`

Expected: all pass.

---

### Task 2: 抽取非自选股通用单证券刷新入口

**Files:**
- Modify: `src/finscope/services/actions.py`
- Modify: `tests/api/test_actions.py`
- Create: `tests/services/test_security_research_cache_refresh.py`

- [ ] **Step 1: 写失败测试，证明非自选股可以刷新且不会写入自选股**

```python
def test_refresh_security_cache_does_not_require_or_create_watchlist_entry(service, repository):
    outcome = service.refresh_security_cache("600000.SH", "浦发银行")
    assert outcome.status in {"succeeded", "partial"}
    assert repository.list_watchlist_entries() == []
    assert outcome.details["scorecard_recalculated"] is True
```

测试使用 monkeypatch 的日线、财务、市场事实和软风险适配器，记录每个领域只调用一次，并断言无 LLM 工厂调用。

- [ ] **Step 2: 运行测试并确认入口不存在而失败**

Run: `python -m pytest tests/services/test_security_research_cache_refresh.py tests/api/test_actions.py -q --basetemp .pytest-tmp-security-refresh-red`

- [ ] **Step 3: 以最小重构抽取通用入口**

```python
def refresh_stock(self, ts_code: str) -> ActionOutcome:
    try:
        entry = self.repository.get_watchlist_entry(ts_code)
    except KeyError:
        return ActionOutcome("refresh", "not_found", "watchlist_stock_not_found")
    return self.refresh_security_cache(entry.ts_code, entry.name)

def refresh_security_cache(self, ts_code: str, name: str) -> ActionOutcome:
    """Refresh one verified security without changing watchlist membership or calling an LLM."""
    if not self.settings.has_tushare_token:
        return ActionOutcome("refresh", "unavailable", "provider_not_configured")
    entry = WatchlistEntry(ts_code=ts_code, name=name)
    try:
        daily = self._refresh_daily(ts_code, name)
        financial = self._refresh_financial(ts_code)
        market = self._refresh_market_facts(ts_code, watchlist_name=name)
        soft_risk = self._refresh_soft_risk_facts(ts_code)
    except Exception:
        return ActionOutcome("refresh", "failed", "provider_request_failed")
    if daily["status"] != "succeeded":
        return ActionOutcome("refresh", "failed", daily.get("error_code") or "provider_request_failed")
    self._recalculate_refreshed_scorecard(entry)
    domain_states = self._refresh_domain_states(daily, financial, market, soft_risk)
    status = "succeeded" if set(domain_states.values()) <= {"available", "skipped"} else "partial"
    return ActionOutcome(
        "refresh", status,
        details={"domain_states": domain_states, "scorecard_recalculated": True},
    )
```

通用入口继续复用 `_refresh_daily`、`_refresh_financial`、`_refresh_market_facts`、`_refresh_soft_risk_facts`；用临时 `WatchlistEntry` 作为确定性扫描输入，但不得调用 `upsert_watchlist_entry`。

- [ ] **Step 4: 区分完整、部分和失败结果**

日线失败时返回 `failed`；日线成功但其他领域缺失时返回 `partial` 并保留成功缓存；评分重算失败返回 `scorecard_recalculation_failed`。`details.domain_states` 只包含 `available/unavailable/empty/skipped`。

- [ ] **Step 5: 运行回归**

Run: `python -m pytest tests/services/test_security_research_cache_refresh.py tests/api/test_actions.py -q --basetemp .pytest-tmp-security-refresh-green`

Expected: all pass，原单股刷新行为不变。

---

### Task 3: 后台任务编排、限速与失败隔离

**Files:**
- Create: `src/finscope/services/csi300_cache_refresh.py`
- Modify: `src/finscope/services/__init__.py`
- Create: `tests/services/test_csi300_cache_refresh.py`

- [ ] **Step 1: 写失败测试覆盖创建、单股失败隔离、停止和继续**

```python
def test_worker_continues_after_one_security_fails(repository, verified_universe):
    outcomes = iter([
        ActionOutcome("refresh", "failed", "provider_request_failed"),
        ActionOutcome("refresh", "succeeded", details={"domain_states": ALL_AVAILABLE}),
    ])
    service = Csi300ResearchCacheRefreshService(
        repository, universe_provider=verified_universe,
        refresh_security=lambda *_: next(outcomes), worker_count=1,
    )
    run = service.create_run(now=NOW)
    service.run(run.run_id, max_items=2)
    items = repository.list_csi300_cache_refresh_items(run.run_id)[:2]
    assert [item.status for item in items] == ["failed", "succeeded"]
```

另测：GET 投影辅助函数不实例化 Provider；同一时间重复创建返回现有活跃任务；`stop` 后不领取新股票；显式 `resume` 重置过期租约；`max_items` 只用于测试和运维，不暴露为浏览器参数。

- [ ] **Step 2: 运行测试并确认服务不存在而失败**

Run: `python -m pytest tests/services/test_csi300_cache_refresh.py -q --basetemp .pytest-tmp-csi300-worker-red`

- [ ] **Step 3: 实现任务创建和冻结目录**

```python
class Csi300ResearchCacheRefreshService:
    def create_run(self, *, now: datetime | None = None) -> Csi300CacheRefreshRun:
        checked_at = now or datetime.now()
        universe = self.universe_provider.fetch(checked_at=checked_at)
        evidence = json.loads(universe.source.excerpt)
        snapshot_hash = str(evidence["snapshot_sha256"])
        self.repository.replace_csi300_constituents(
            universe.constituents, source=universe.source, synced_at=checked_at,
        )
        return self.repository.create_csi300_cache_refresh_run(
            run_id=uuid4().hex, members=universe.constituents,
            universe_source_id=universe.source.source_id,
            universe_snapshot_hash=snapshot_hash, created_at=checked_at,
        )
```

来源快照哈希必须从已验证的目录 `SourceReference.excerpt` 读取；无法验证 300 只时不创建任务并保留旧目录。

- [ ] **Step 4: 实现两个工作线程和速率限制**

使用 `ThreadPoolExecutor(max_workers=2)`；每个工作线程循环原子领取一个 item，网络请求前不持有 SQLite 事务。通过可注入 `rate_limiter.acquire()` 限速，测试使用无等待实现。一个 item 完成后立即落盘；异常统一映射为 `provider_request_failed`。

- [ ] **Step 5: 实现状态投影**

```python
def project_csi300_cache_refresh_status(repository, run=None) -> dict[str, object]:
    resolved_run = run or repository.get_latest_csi300_cache_refresh_run()
    if resolved_run is None:
        return empty_csi300_cache_refresh_status()
    items = repository.list_csi300_cache_refresh_items(resolved_run.run_id)
    processed = [item for item in items if item.status in TERMINAL_ITEM_STATES]
    running = [item.ts_code for item in items if item.status == "running"]
    members = repository.list_csi300_constituents()
    member_codes = {item.ts_code for item in members}
    cards = [card for card in repository.list_latest_scorecards() if card.ts_code in member_codes]
    cached_count = count_fresh_csi300_daily_cache(repository, members)
    return {
        "state": resolved_run.status,
        "run_id": resolved_run.run_id,
        "total_count": resolved_run.member_count,
        "processed_count": len(processed),
        "cached_count": cached_count,
        "scorecard_count": len(cards),
        "eligible_count": sum(card.deep_research_eligible for card in cards),
        "current_symbols": running,
        "error_code": resolved_run.error_code,
    }
```

只从 SQLite 计算，不访问 Provider。

- [ ] **Step 6: 运行服务测试**

Run: `python -m pytest tests/services/test_csi300_cache_refresh.py tests/storage/test_csi300_cache_refresh_ledger.py -q --basetemp .pytest-tmp-csi300-worker-green`

Expected: all pass.

---

### Task 4: FastAPI 显式写端点与只读状态端点

**Files:**
- Create: `src/finscope/api/schemas/csi300_refresh.py`
- Create: `src/finscope/api/routers/csi300_refresh.py`
- Modify: `src/finscope/api/main.py`
- Create: `tests/api/test_csi300_cache_refresh.py`

- [ ] **Step 1: 写失败 API 测试**

```python
def test_latest_refresh_status_is_get_only_and_never_starts_work(api_client, sentinel):
    response = api_client.get("/api/v1/csi300/cache-refresh-runs/latest")
    assert response.status_code == 200
    assert response.json()["data"]["state"] == "none"
    assert sentinel.provider_calls == []

def test_create_refresh_run_is_explicit_post(api_client, sentinel):
    response = api_client.post("/api/v1/csi300/cache-refresh-runs")
    assert response.status_code == 202
    assert sentinel.created == 1
    assert sentinel.background_run_ids == [response.json()["data"]["run_id"]]
```

- [ ] **Step 2: 运行测试并确认 404 失败**

Run: `python -m pytest tests/api/test_csi300_cache_refresh.py -q --basetemp .pytest-tmp-csi300-api-red`

- [ ] **Step 3: 定义严格 DTO**

`Csi300CacheRefreshRunDTO` 必须包含 `state/run_id/total_count/processed_count/succeeded_count/partial_count/failed_count/skipped_count/cached_count/scorecard_count/eligible_count/current_symbols/created_at/updated_at/error_code`，所有集合和数值都有 Pydantic 类型约束。

- [ ] **Step 4: 实现路由和依赖注入**

```python
@router.post("/csi300/cache-refresh-runs", status_code=202)
def create_run(
    background_tasks: BackgroundTasks,
    request: Request,
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[Csi300CacheRefreshRunDTO]:
    service = _service(request, repository, settings)
    run = service.create_run()
    background_tasks.add_task(service.run, run.run_id)
    return ApiEnvelope(data=service.project(run.run_id))
```

`resume` 和 `stop` 必须是 POST；`latest` 和按 ID 查询必须是纯 GET。测试可通过 `app.state.csi300_cache_refresh_service` 注入 sentinel，禁止 GET 构造默认 Provider。

- [ ] **Step 5: 运行 API 与 GET 纯度回归**

Run: `python -m pytest tests/api/test_csi300_cache_refresh.py tests/api/test_actions.py tests/api/test_overview.py -q --basetemp .pytest-tmp-csi300-api-green`

Expected: all pass.

---

### Task 5: React DTO、API Adapter 与任务进度组件

**Files:**
- Modify: `web/src/types/api.ts`
- Modify: `web/src/api/parsers.ts`
- Create: `web/src/api/csi300Refresh.ts`
- Create: `web/src/features/overview/Csi300RefreshProgress.tsx`
- Create: `web/src/features/overview/Csi300RefreshProgress.test.tsx`
- Modify: `web/src/styles/globals.css`

- [ ] **Step 1: 写失败组件和 Parser 测试**

覆盖：`state=none`、运行中计数、部分失败、停止、错误码中文映射；恶意字符串数值或未知数组结构必须被 parser 拒绝。

```tsx
expect(screen.getByText('已处理 42 / 300')).toBeVisible()
expect(screen.getByText('成功 30 · 部分完成 8 · 失败 4')).toBeVisible()
expect(screen.getByText('缓存覆盖 58/300')).toBeVisible()
```

- [ ] **Step 2: 运行测试并确认组件/API 不存在而失败**

Run: `npm.cmd test -- --run src/features/overview/Csi300RefreshProgress.test.tsx`

- [ ] **Step 3: 实现 DTO 与严格 parser**

```ts
export interface Csi300CacheRefreshRun {
  state: 'none' | 'queued' | 'running' | 'partial' | 'completed' | 'failed' | 'stopped'
  run_id: string | null
  total_count: number
  processed_count: number
  succeeded_count: number
  partial_count: number
  failed_count: number
  skipped_count: number
  cached_count: number
  scorecard_count: number
  eligible_count: number
  current_symbols: string[]
  created_at: string | null
  updated_at: string | null
  error_code: string | null
}
```

- [ ] **Step 4: 实现显式 POST 和只读 GET Adapter**

```ts
getLatestCsi300Refresh(signal?)
createCsi300Refresh()
resumeCsi300Refresh(runId)
stopCsi300Refresh(runId)
```

- [ ] **Step 5: 实现紧凑进度条组件**

组件只接收后端 DTO 和回调，不计算资格；按钮 loading/disabled 明确，错误只展示安全中文文案。

- [ ] **Step 6: 运行测试、类型和 lint**

Run: `npm.cmd test -- --run src/features/overview/Csi300RefreshProgress.test.tsx && npm.cmd run typecheck && npm.cmd run lint`

Expected: all pass.

---

### Task 6: 今日候选页接入后台任务并删除自选股卡片

**Files:**
- Modify: `web/src/features/overview/OverviewPage.tsx`
- Modify: `web/src/features/overview/overview.test.tsx`

- [ ] **Step 1: 写失败页面测试**

```tsx
it('does not render the watchlist priority carousel but keeps the candidate table', async () => {
  renderOverview()
  expect(await screen.findByRole('table', { name: '候选股票表' })).toBeVisible()
  expect(screen.queryByRole('heading', { name: '自选股 · 优先研究候选' })).not.toBeInTheDocument()
})

it('creates refresh only after an explicit click and polls only while active', async () => {
  renderOverview()
  await screen.findByText('已启用自选股真实缓存')
  expect(requests.filter((item) => item.method === 'POST')).toEqual([])
  fireEvent.click(screen.getByRole('button', { name: '扩充沪深 300 研究缓存' }))
  await waitFor(() => expect(requests).toContainEqual({
    method: 'POST', path: '/api/v1/csi300/cache-refresh-runs',
  }))
})
```

首载允许 GET `/overview` 和 GET `/csi300/cache-refresh-runs/latest`，不得出现 POST。点击“扩充沪深 300 研究缓存”后才 POST。

- [ ] **Step 2: 运行页面测试并确认旧自选股卡片导致失败**

Run: `npm.cmd test -- --run src/features/overview/overview.test.tsx`

- [ ] **Step 3: 接入 TanStack Query**

任务 `queued/running` 时 `refetchInterval=3000`，终态为 `false`。创建、继续和停止成功后仅失效 `['csi300-refresh-latest']` 与 `['overview']`；页面 GET 不触发 mutation。

- [ ] **Step 4: 删除自选股轮播调用并更新按钮/状态说明**

保留 `<CandidateTable candidates={candidates} />`，删除第二个 `PriorityCandidateCarousel`。沪深 300 标题说明显示 `eligible_count` 和 `cached_count/member_count`，并保留“未缓存不代表低分或无风险”。

- [ ] **Step 5: 运行页面回归**

Run: `npm.cmd test -- --run src/features/overview/overview.test.tsx src/features/overview/Csi300RefreshProgress.test.tsx`

Expected: all pass.

---

### Task 7: 两张卡片也可连续运行的无缝循环轨道

**Files:**
- Modify: `web/src/features/overview/PriorityCandidateCarousel.tsx`
- Modify: `web/src/features/overview/PriorityCandidateCarousel.test.tsx`
- Modify: `web/src/styles/globals.css`

- [ ] **Step 1: 写失败测试固定真正循环语义**

覆盖以下行为：

```tsx
it('autoplays two candidates even when one sequence is narrower than the viewport', () => {
  const rail = renderCarousel(candidates.slice(0, 2), { railWidth: 1200, cycleWidth: 512 })
  runNextFrame(0)
  runNextFrame(1000)
  expect(rail.scrollLeft).toBeGreaterThan(0)
})

it('wraps by exactly one source sequence without reversing direction', () => {
  const rail = renderCarousel(candidates.slice(0, 2), { railWidth: 1200, cycleWidth: 512 })
  rail.scrollLeft = 510
  runNextFrame(0)
  runNextFrame(100)
  expect(rail.scrollLeft).toBeLessThan(20)
  const wrappedOffset = rail.scrollLeft
  runNextFrame(200)
  expect(rail.scrollLeft).toBeGreaterThan(wrappedOffset)
})

it('marks visual copies aria-hidden and removes their links from tab order', () => {
  renderCarousel(candidates.slice(0, 2), { railWidth: 1200, cycleWidth: 512 })
  const copies = screen.getAllByTestId('priority-candidate-cycle-copy')
  expect(copies.every((copy) => copy.getAttribute('aria-hidden') === 'true')).toBe(true)
  expect(copies.flatMap((copy) => within(copy).getAllByRole('link', { hidden: true }))
    .every((link) => link.getAttribute('tabindex') === '-1')).toBe(true)
})

it('recalculates copy count after resize without a blank segment', () => {
  renderCarousel(candidates.slice(0, 2), { railWidth: 600, cycleWidth: 512 })
  const before = screen.getAllByTestId('priority-candidate-cycle-copy').length
  setMeasuredRailWidth(1400)
  fireEvent(window, new Event('resize'))
  expect(screen.getAllByTestId('priority-candidate-cycle-copy').length).toBeGreaterThan(before)
})
```

保留已有暂停、拖动误跳转、reduced-motion 和滚轮边界测试；删除 ping-pong 反向预期。

- [ ] **Step 2: 运行测试并确认当前“不溢出不启动”而失败**

Run: `npm.cmd test -- --run src/features/overview/PriorityCandidateCarousel.test.tsx`

- [ ] **Step 3: 实现周期测量与视觉副本**

第一组候选为可访问源序列；使用 `ResizeObserver` 测量轨道和源序列宽度，重复组数为：

```ts
Math.max(2, Math.ceil(railWidth / sourceCycleWidth) + 2)
```

副本组 `aria-hidden="true"`，其中 `<Link tabIndex={-1}>`。React key 使用 `copyIndex-tsCode`，不得产生重复 DOM id。

- [ ] **Step 4: 实现单向 rAF 循环**

每帧只增加 `scrollLeft`；当 `scrollLeft >= sourceCycleWidth` 时执行 `scrollLeft -= sourceCycleWidth`。不得改变方向，不得留下空白区。手动向左位于起点时先增加一个周期再滚动。

- [ ] **Step 5: 保留交互和可访问性边界**

悬停、焦点、拖动和手动暂停停止 rAF；reduced-motion 不复制自动轨道且不启动 rAF；拖动后的 click 继续被抑制。

- [ ] **Step 6: 运行组件回归**

Run: `npm.cmd test -- --run src/features/overview/PriorityCandidateCarousel.test.tsx`

Expected: all pass.

---

### Task 8: 文档、全量回归与真实任务验收

**Files:**
- Modify: `README.md`
- Modify: `docs/react_fastapi_runbook.md`
- Modify: `docs/deployment_operations.md`
- Modify: `docs/superpowers/plans/2026-07-28-csi300-research-cache-refresh-and-loop-carousel.md`

- [ ] **Step 1: 更新运行边界与操作说明**

明确：创建/继续/停止是显式 POST；轮询是 SQLite-only GET；任务不调用 LLM；关闭页面可继续，服务重启后需显式继续；未缓存不代表低分或无风险。

- [ ] **Step 2: 完整后端验证**

Run:

```powershell
python -m pytest -q --basetemp .pytest-tmp-csi300-refresh-full
python -m compileall -q src app.py
python -m pip check
```

Expected: 0 failures，允许记录既有 Altair 弃用警告。

- [ ] **Step 3: 完整前端验证**

Run:

```powershell
Set-Location web
npm.cmd test -- --run --reporter=dot
npm.cmd run typecheck
npm.cmd run lint
npm.cmd run build
```

Expected: 0 failures；Vite 大包体积警告单独记录为性能事项。

- [ ] **Step 4: 真实小批次验收后继续全量任务**

在真实 `.env` 配置下显式创建任务，先通过服务层 `run(run_id, max_items=5)` 验证：

- 目录仍为 300；
- 至少一个此前未缓存成员新增真实日线；
- 单股台账有来源状态和安全错误码；
- 自选股数量不增加；
- 无 LLM 调用；
- Overview 缓存覆盖和合格候选只按真实结果变化。

小批次通过后从同一 `run_id` 继续后台任务，不创建重复运行。若 Provider 限流，任务保持 `partial` 或 `running` 并可显式继续，不以 Demo 数据填补。

- [ ] **Step 5: 更新本计划勾选状态并汇报真实数字**

报告运行状态、已处理/300、缓存覆盖、可评分数量、合格候选数量、失败和部分完成数量；不得把任务已创建写成全量缓存已完成。
