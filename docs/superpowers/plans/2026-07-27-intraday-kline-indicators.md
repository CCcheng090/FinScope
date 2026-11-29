# FinScope 分时与 K 线指标优化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将自选股图表改造成固定一分钟 VWAP 分时图和支持日/周/月/季 K 线、EMA8 与可配置 BOLL 的真实缓存工作台。

**Architecture:** K 线仍只请求 FastAPI 的 `daily-bars?range=all`，浏览器将真实日线聚合为四个周期并计算展示指标。分时固定读写 `period=1`：GET 只读 SQLite，唯一的刷新按钮 POST 到既有 AKShare 边界；VWAP 与前收由已返回的真实缓存计算。

**Tech Stack:** React、TypeScript、TanStack Query、Zustand persist、Lightweight Charts、Vitest、Playwright、FastAPI、SQLite。

---

### Task 1: 纯周期、BOLL、VWAP 与前收计算

**Files:**
- Create: `web/src/components/charts/chartTransforms.ts`
- Create: `web/src/components/charts/chartTransforms.test.ts`
- Modify: `web/src/components/charts/technicalIndicators.ts`
- Modify: `web/src/components/charts/technicalIndicators.test.ts`

- [ ] **Step 1: 写失败测试。**

```ts
expect(aggregateBars(bars, 'week')).toMatchObject([{ open: 10, high: 14, low: 9, close: 13, volume: 300 }])
expect(calculateBoll(bars, { period: 3, multiplier: 2 }).at(-1)).toMatchObject({ middle: expect.any(Number), upper: expect.any(Number), lower: expect.any(Number) })
expect(calculateVwap(intradayBars).at(-1)).toBeCloseTo(10.67, 2)
expect(previousCloseForSession(dailyBars, '2026-07-24')).toBe(72.3)
```

- [ ] **Step 2: 运行失败测试。**

Run: `npm test -- --run src/components/charts/chartTransforms.test.ts src/components/charts/technicalIndicators.test.ts`

Expected: FAIL，因为聚合、BOLL、VWAP 与前收函数尚未存在。

- [ ] **Step 3: 最小实现。**

实现 `aggregateBars(bars, interval)`，使用 ISO 周、日历月和季度键；实现 `calculateBoll`，不满足完整窗口时返回 `null`；实现 `calculateVwap` 采用 `(high + low + close) / 3`；实现 `previousCloseForSession` 仅选择目标日期前最后一根日线。

- [ ] **Step 4: 运行通过测试。**

Run: `npm test -- --run src/components/charts/chartTransforms.test.ts src/components/charts/technicalIndicators.test.ts`

Expected: PASS。

### Task 2: 指标参数模型与设置抽屉

**Files:**
- Modify: `web/src/components/charts/chartPreferenceStore.ts`
- Modify: `web/src/components/charts/chartPreferenceStore.test.ts`
- Modify: `web/src/components/charts/IndicatorSettingsDrawer.tsx`
- Modify: `web/src/components/charts/IndicatorSettingsDrawer.test.tsx`

- [ ] **Step 1: 写失败测试。**

```ts
expect(defaultIndicatorParameters.ema).toEqual([8, 13, 21, 55, 144, 169, 288, 338])
expect(store.forStock('002156.SZ').boll).toEqual({ period: 20, multiplier: 2 })
```

- [ ] **Step 2: 运行失败测试。**

Run: `npm test -- --run src/components/charts/chartPreferenceStore.test.ts src/components/charts/IndicatorSettingsDrawer.test.tsx`

Expected: FAIL，因为现有 Store 只有两根 EMA 且没有 BOLL。

- [ ] **Step 3: 最小实现。**

给 `IndicatorParameters` 增加 `boll: { period: number; multiplier: number }`；EMA 必须恰为 8 个、递增、范围 2–500；BOLL 周期范围 2–250、倍数范围 0.5–5 且步长 0.1；抽屉仅展示 K 线设置并保存到同一个股票键。

- [ ] **Step 4: 运行通过测试。**

Run: `npm test -- --run src/components/charts/chartPreferenceStore.test.ts src/components/charts/IndicatorSettingsDrawer.test.tsx`

Expected: PASS。

### Task 3: 固定一分钟分时模式

**Files:**
- Modify: `web/src/components/charts/StockKlineChart.tsx`
- Modify: `web/src/components/charts/stockKlineMetrics.css`
- Modify: `web/src/features/research/workbenchArchive.test.tsx`

- [ ] **Step 1: 写失败组件测试。**

```ts
await user.click(screen.getByText('分时', { exact: true }))
expect(screen.queryByLabel('分时周期')).not.toBeInTheDocument()
expect(screen.queryByRole('button', { name: '指标设置' })).not.toBeInTheDocument()
expect(screen.getByRole('button', { name: '刷新分时数据' })).toBeVisible()
```

- [ ] **Step 2: 运行失败测试。**

Run: `npm test -- --run src/features/research/workbenchArchive.test.tsx`

Expected: FAIL，因为当前分时有周期选择器和指标设置入口。

- [ ] **Step 3: 最小实现。**

分时 Query 与刷新固定 `period='1'`；仅绘制黑色 LineSeries、`#d99016` 黄色细实线 VWAP、灰色虚线前收；移除 K 线 candles/均线/副图；Tooltip 仅放分时字段。前收缺失显示明确说明，分时没有指标抽屉。

- [ ] **Step 4: 运行通过测试。**

Run: `npm test -- --run src/features/research/workbenchArchive.test.tsx`

Expected: PASS。

### Task 4: 四周期 K 线与主图 BOLL

**Files:**
- Modify: `web/src/components/charts/StockKlineChart.tsx`
- Modify: `web/src/components/charts/stockKlineMetrics.css`
- Modify: `web/src/types/api.ts`
- Modify: `web/src/api/stocks.ts`
- Modify: `web/src/features/research/workbenchArchive.test.tsx`

- [ ] **Step 1: 写失败组件测试。**

```ts
expect(screen.getByLabel('K线周期')).toHaveTextContent('日K')
expect(screen.queryByLabel('日线范围')).not.toBeInTheDocument()
await user.click(screen.getByText('周K', { exact: true }))
expect(screen.getByText('EMA338：历史不足')).toBeVisible()
```

- [ ] **Step 2: 运行失败测试。**

Run: `npm test -- --run src/features/research/workbenchArchive.test.tsx`

Expected: FAIL，因为当前只有日线范围按钮且没有周期聚合。

- [ ] **Step 3: 最小实现。**

日线请求固定 `range=all`；使用 `aggregateBars` 生成当前周期蜡烛；工具栏替换为日K/周K/月K/季K；主图叠加 MA、EMA 八线、BOLL 三线的独立显示开关；BOLL 与不足历史状态加入 Tooltip/图例；副图仍为成交量、MACD、KDJ 单选。

- [ ] **Step 4: 运行通过测试。**

Run: `npm test -- --run src/features/research/workbenchArchive.test.tsx src/components/charts/chartTransforms.test.ts`

Expected: PASS。

### Task 5: Provider 边界、构建与视觉验收

**Files:**
- Modify: `web/e2e/finscope.spec.ts`

- [ ] **Step 1: 写失败端到端测试。**

```ts
await page.goto('/watchlist/002156.SZ')
await page.getByText('分时', { exact: true }).click()
expect(intradayRequests).toEqual(['GET /api/v1/stocks/002156.SZ/intraday-bars?period=1'])
await page.getByRole('button', { name: '刷新分时数据' }).click()
await expect.poll(() => intradayRequests.some((item) => item.startsWith('POST '))).toBe(true)
```

- [ ] **Step 2: 运行失败测试。**

Run: `npm run test:e2e -- --grep "一分钟分时"`

Expected: FAIL，因为旧页面请求 5 分钟且呈现多余控件。

- [ ] **Step 3: 补充最小断言并执行最终验证。**

Run:

```powershell
npm test -- --run src/components/charts/technicalIndicators.test.ts src/components/charts/chartTransforms.test.ts src/components/charts/chartPreferenceStore.test.ts src/features/research/workbenchArchive.test.tsx
npm run typecheck
npm run lint
npx vite build
npm run test:e2e -- --grep "一分钟分时|initial load"
```

Expected: 全部通过；初始加载无 Provider POST；视觉检查分时无粒度/指标设置，K 线可切换四周期。
