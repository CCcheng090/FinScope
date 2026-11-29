# 优先研究候选滚动区 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在今日候选页使用真实后端候选数据展示可横向浏览的优先研究候选卡片。

**Architecture:** 新建纯展示组件，将候选数组、扫描状态和路由编码作为输入；`OverviewPage` 负责截取已有后端排序结果并放置组件。组件不包含评分、Provider、LLM 或轮询逻辑。

**Tech Stack:** React 18、TypeScript、React Router、Ant Design、Vitest、Testing Library。

---

### Task 1: 编写候选滚动区失败测试

**Files:**
- Modify: `web/src/features/overview/overview.test.tsx`
- Create: `web/src/features/overview/PriorityCandidateCarousel.tsx`

- [ ] **Step 1: 写失败测试**

```tsx
it('renders cache candidates as links and labels an unconnected CSI 300 scope as watchlist research candidates', async () => {
  renderOverview()
  expect(await screen.findByRole('heading', { name: '自选股 · 优先研究候选' })).toBeVisible()
  expect(screen.getByRole('link', { name: /贵州茅台 600519\.SH/ })).toHaveAttribute('href', '/watchlist/600519.SH')
  expect(screen.getByText('研究候选 ≠ 买入推荐')).toBeVisible()
})
```

- [ ] **Step 2: 验证测试失败**

Run: `npm test -- --run src/features/overview/overview.test.tsx`

Expected: FAIL，因为滚动区标题和研究候选提示尚不存在。

### Task 2: 实现纯展示候选滚动组件

**Files:**
- Create: `web/src/features/overview/PriorityCandidateCarousel.tsx`
- Modify: `web/src/styles/globals.css`

- [ ] **Step 1: 添加组件接口和状态安全标题**

```tsx
export function PriorityCandidateCarousel({ candidates, csi300Status }: {
  candidates: OverviewCandidate[]
  csi300Status: string
}) {
  if (!candidates.length) return null
  const connected = !/未接通|未覆盖|待接入/.test(csi300Status)
  const scopeLabel = connected ? '沪深 300' : '自选股'
  return <section aria-labelledby="priority-candidate-title">{/* cards */}</section>
}
```

- [ ] **Step 2: 渲染最多十个后端候选与规范链接**

```tsx
{candidates.slice(0, 10).map((candidate, index) => (
  <Link key={candidate.ts_code} to={`/watchlist/${encodeURIComponent(candidate.ts_code)}`}>
    <span>{String(index + 1).padStart(2, '0')}</span>
    <strong>{candidate.name}</strong><code>{candidate.ts_code}</code>
    <span>{candidate.score.toFixed(0)}</span><span>{Math.round(candidate.coverage_rate * 100)}%</span>
  </Link>
))}
```

- [ ] **Step 3: 添加可读的横向滚动样式**

```css
.priority-candidate-track { display:flex; gap:12px; overflow-x:auto; scroll-snap-type:x proximity; }
.priority-candidate-card { flex:0 0 248px; scroll-snap-align:start; }
```

- [ ] **Step 4: 运行定向测试**

Run: `npm test -- --run src/features/overview/overview.test.tsx`

Expected: PASS。

### Task 3: 接入概览页并完成交互验收

**Files:**
- Modify: `web/src/features/overview/OverviewPage.tsx`
- Modify: `web/src/features/overview/overview.test.tsx`

- [ ] **Step 1: 在统计卡片和候选表之间接入组件**

```tsx
<PriorityCandidateCarousel
  candidates={candidates}
  csi300Status={overview.csi300_scan.status}
/>
```

- [ ] **Step 2: 覆盖空候选不显示组件的回归断言**

```tsx
expect(screen.queryByRole('heading', { name: '自选股 · 优先研究候选' })).not.toBeInTheDocument()
```

- [ ] **Step 3: 运行验证命令**

Run: `npm test -- --run src/features/overview/overview.test.tsx && npm run build`

Expected: 定向测试通过，TypeScript 与 Vite 构建成功。

### Task 4: 全量回归

**Files:**
- No production file changes.

- [ ] **Step 1: 运行完整测试集**

Run: `npm test -- --run --reporter=dot`

Expected: 0 failed tests。

- [ ] **Step 2: 执行浏览器视觉检查**

Run: 在本机打开今日候选，确认卡片没有演示标识、标题与实际扫描范围一致，横向滚动和链接可用。

> 当前工作目录不是 Git 仓库，无法执行计划中的提交步骤；文件修改和测试结果以本地工作区为准。
