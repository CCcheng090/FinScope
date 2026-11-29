# 删除自选股优先研究候选轮播 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 从今日候选页删除“自选股 · 优先研究候选”轮播，同时保留沪深 300 轮播和候选股票表格。

**Architecture:** 共享 `PriorityCandidateCarousel` 继续由沪深 300 区域使用；只删除 `OverviewPage` 使用 `overview.candidates` 渲染的第二个实例。页面测试固定展示边界，后端与数据契约不变。

**Tech Stack:** React 18、TypeScript、Ant Design、TanStack Query、Vitest、Testing Library。

**Workspace note:** 当前目录不是有效 Git 工作区，因此无法创建 worktree 或提交；修改在共享工作区原地进行并保护用户现有文件。

---

### Task 1: 固定页面展示边界并移除自选股轮播

**Files:**
- Modify: `web/src/features/overview/overview.test.tsx`
- Modify: `web/src/features/overview/OverviewPage.tsx`

- [x] **Step 1: 写失败测试**

在页面测试中增加一个用例，同时断言自选股轮播消失且候选表存在：

```tsx
it('removes the watchlist priority carousel while keeping the candidate table', async () => {
  renderOverview()

  expect(await screen.findByRole('table', { name: '候选股票表' })).toBeVisible()
  expect(screen.queryByRole('heading', { name: '自选股 · 优先研究候选' })).not.toBeInTheDocument()
})
```

保留并调整沪深 300 场景用例，使其在 `csi300_candidates` 有真实数据时断言：

```tsx
expect(await screen.findByRole('heading', { name: '沪深 300 · 优先研究候选' })).toBeVisible()
expect(screen.queryByRole('heading', { name: '自选股 · 优先研究候选' })).not.toBeInTheDocument()
```

- [x] **Step 2: 运行测试并确认按预期失败**

Run:

```powershell
Set-Location web
npm.cmd test -- --run src/features/overview/overview.test.tsx
```

Expected: FAIL，因为当前页面仍渲染“自选股 · 优先研究候选”。

- [x] **Step 3: 删除唯一页面调用**

从 `OverviewPage.tsx` 删除：

```tsx
<PriorityCandidateCarousel candidates={candidates} csi300Status={overview.csi300_scan.status} />
```

保留使用 `overview.csi300_candidates` 且 `scope="csi300"` 的实例，不修改共享组件。

- [x] **Step 4: 清理失效的页面级测试**

删除只验证自选股轮播标题、链接、免责声明、滚轮和拖动行为的页面用例；这些交互继续由 `PriorityCandidateCarousel.test.tsx` 覆盖。保留候选为空、沪深 300 状态和 GET 纯度测试。

- [x] **Step 5: 运行定向回归**

Run:

```powershell
Set-Location web
npm.cmd test -- --run src/features/overview/overview.test.tsx src/features/overview/PriorityCandidateCarousel.test.tsx
```

Expected: 两个测试文件全部通过。

- [x] **Step 6: 运行静态与生产构建验收**

Run:

```powershell
Set-Location web
npm.cmd run typecheck
npm.cmd run lint
npm.cmd run build
```

Expected: 命令均以退出码 0 完成；允许记录既有 Vite 包体积警告。
