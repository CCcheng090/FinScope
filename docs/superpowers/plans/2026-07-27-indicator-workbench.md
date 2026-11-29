# FinScope 指标与分时图 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将自选股图表升级为 A 股红涨绿跌的日线指标工作台，并在用户显式刷新时提供真实、可缓存的 AKShare 分时图。

**Architecture:** 日线 EMA、MACD、KDJ 在浏览器中仅对 FastAPI 返回的 SQLite 日线计算，指标参数由 Zustand 持久化到浏览器。分时行情以 FastAPI POST 作为唯一 Provider 边界：AKShare 请求、字段校验、来源记录和 SQLite 原子缓存均在后端完成；React 普通 GET 只读取缓存。

**Tech Stack:** React 18、TypeScript、Zustand、TanStack Query、Lightweight Charts、FastAPI、SQLite、AKShare、pytest、Vitest。

---

### Task 1: 日线指标计算与参数持久化

**Files:**
- Create: `web/src/components/charts/technicalIndicators.ts`
- Create: `web/src/components/charts/technicalIndicators.test.ts`
- Create: `web/src/components/charts/chartPreferenceStore.ts`
- Create: `web/src/components/charts/chartPreferenceStore.test.ts`

- [ ] **Step 1: 写入失败测试，固定 EMA、MACD、KDJ 和无足够历史数据的边界。**

```ts
expect(calculateEma([{ close: 10 }, { close: 12 }, { close: 11 }], 2)).toEqual([10, 11.33, 11.11])
expect(calculateMacd(bars, { fast: 12, slow: 26, signal: 9 }).at(-1)).toMatchObject({ dif: expect.any(Number), dea: expect.any(Number), histogram: expect.any(Number) })
expect(calculateKdj(bars, { period: 9, kSmooth: 3, dSmooth: 3 }).at(-1)).toMatchObject({ k: expect.any(Number), d: expect.any(Number), j: expect.any(Number) })
expect(calculateKdj(bars.slice(0, 8), { period: 9, kSmooth: 3, dSmooth: 3 })).toEqual([])
```

- [ ] **Step 2: 运行测试确认失败。**

Run: `npm test -- --run src/components/charts/technicalIndicators.test.ts src/components/charts/chartPreferenceStore.test.ts`

Expected: FAIL，因为指标模块和设置 Store 尚不存在。

- [ ] **Step 3: 实现纯计算与本地偏好 Store。**

```ts
export type IndicatorParameters = {
  ma: number[]; ema: number[]; macd: { fast: number; slow: number; signal: number }; kdj: { period: number; kSmooth: number; dSmooth: number }
}
export const defaultIndicatorParameters: IndicatorParameters = {
  ma: [5, 20, 60], ema: [12, 26], macd: { fast: 12, slow: 26, signal: 9 }, kdj: { period: 9, kSmooth: 3, dSmooth: 3 },
}
```

`calculateEma` 必须以首个 close 作为初始值，并按 `alpha = 2 / (period + 1)` 迭代。MACD 使用 DIF=EMA(fast)-EMA(slow)、DEA=EMA(DIF, signal)、Histogram=2*(DIF-DEA)。KDJ 只在完整滚动窗口出现后返回，以 50 初始化 K/D；参数验证范围为 MA/EMA 2–250、MACD fast 2–100、slow fast+1–250、signal 2–100、KDJ period 2–100、平滑 1–30。

- [ ] **Step 4: 运行测试确认通过。**

Run: `npm test -- --run src/components/charts/technicalIndicators.test.ts src/components/charts/chartPreferenceStore.test.ts`

Expected: PASS。

### Task 2: 分时缓存领域模型、SQLite 和 Provider

**Files:**
- Create: `src/finscope/data/intraday.py`
- Create: `src/finscope/services/intraday_refresh.py`
- Modify: `src/finscope/storage/sqlite.py`
- Create: `tests/test_intraday_refresh.py`
- Modify: `tests/test_sqlite.py`

- [ ] **Step 1: 写失败测试，验证 5 分钟 AKShare 响应规范化、来源记录及原子缓存替换。**

```python
result = service.refresh("002156.SZ", period="5", session_date=date(2026, 7, 24))
assert result.state == "available"
assert repository.get_intraday_bars("002156.SZ", period="5", session_date=date(2026, 7, 24))[0].close == 76.64
assert repository.get_sources([result.source_ids[0]])[0].title.startswith("AKShare 5分钟行情")
```

- [ ] **Step 2: 运行后端测试确认失败。**

Run: `python -m pytest tests/test_intraday_refresh.py tests/test_sqlite.py -q --basetemp .tmp-intraday-red -p no:cacheprovider`

Expected: FAIL，因为缓存模型、仓储方法与服务尚不存在。

- [ ] **Step 3: 实现 `IntradayBar`、SQLite 表、AKShare 服务。**

表 `intraday_bars` 主键为 `(ts_code, period, traded_at)`；`intraday_cache_status` 主键为 `(ts_code, period, session_date)`。服务仅接受 `1/5/15/30/60`，将 `002156.SZ` 转为 `002156` 调用 `ak.stock_zh_a_hist_min_em`，要求 `时间、开盘、最高、最低、收盘、成交量` 六列完整且有限数值。每次成功刷新先写 `sources`，后以事务删除同代码/周期/交易日旧条目并插入完整新集合；失败仅保存 `unavailable` 状态和安全错误码。

- [ ] **Step 4: 运行后端测试确认通过。**

Run: `python -m pytest tests/test_intraday_refresh.py tests/test_sqlite.py -q --basetemp .tmp-intraday-green -p no:cacheprovider`

Expected: PASS。

### Task 3: FastAPI 分时读写接口

**Files:**
- Modify: `src/finscope/api/schemas/stocks.py`
- Modify: `src/finscope/api/routers/stocks.py`
- Modify: `src/finscope/api/routers/actions.py`
- Modify: `src/finscope/services/actions.py`
- Create: `tests/api/test_intraday_routes.py`

- [ ] **Step 1: 写失败路由测试。**

```python
response = client.get("/api/v1/stocks/002156.SZ/intraday-bars?period=5&session_date=2026-07-24")
assert response.status_code == 200
assert response.json()["data"]["state"] == "可用"
refresh = client.post("/api/v1/stocks/002156.SZ/intraday-bars/refresh", json={"period": "5"})
assert refresh.status_code == 200
assert refresh.json()["data"]["operation"] == "intraday_refresh"
```

- [ ] **Step 2: 运行确认失败。**

Run: `python -m pytest tests/api/test_intraday_routes.py -q --basetemp .tmp-intraday-api-red -p no:cacheprovider`

Expected: FAIL，路由尚不存在。

- [ ] **Step 3: 实现缓存 GET 与显式刷新 POST。**

GET 只能调用 `repository.get_intraday_bars`；POST 只能调用 `ActionService.refresh_intraday`，不得在构造 API 或 GET 时导入/请求 AKShare。GET 返回 `可用/数据缺失/来源不可用`、缓存交易日、最后刷新时间和 bars；POST 返回既有 `ActionOutcomeDTO`，失败保持旧缓存。

- [ ] **Step 4: 运行确认通过。**

Run: `python -m pytest tests/api/test_intraday_routes.py -q --basetemp .tmp-intraday-api-green -p no:cacheprovider`

Expected: PASS。

### Task 4: React API Adapter、A 股图表与可配置指标

**Files:**
- Modify: `web/src/types/api.ts`
- Modify: `web/src/api/stocks.ts`
- Modify: `web/src/api/actions.ts`
- Modify: `web/src/api/parsers.ts`
- Modify: `web/src/app/dataBoundary.ts`
- Modify: `web/src/components/charts/StockKlineChart.tsx`
- Modify: `web/src/components/charts/stockKlineMetrics.css`
- Create: `web/src/components/charts/IndicatorSettingsDrawer.tsx`
- Create: `web/src/components/charts/IndicatorTooltip.tsx`
- Modify: `web/src/features/research/workbenchArchive.test.tsx`

- [ ] **Step 1: 写失败前端测试。**

```ts
expect(screen.getByRole('button', { name: '刷新分时数据' })).toBeVisible()
expect(screen.getByRole('button', { name: '指标设置' })).toBeVisible()
expect(screen.getByText('MACD')).toBeVisible()
expect(screen.queryByText('MA20 71.29')).not.toBeInTheDocument()
```

- [ ] **Step 2: 运行确认失败。**

Run: `npm test -- --run src/features/research/workbenchArchive.test.tsx`

Expected: FAIL，新控件和 Tooltip 尚不存在。

- [ ] **Step 3: 实现图表交互。**

K 线颜色改为 `upColor/wickUpColor=#df4b62`、`downColor/wickDownColor=#1b9b6b`；成交量柱采用相同逻辑。移除右价轴 MA 标签，仅保留交叉光标和 React Tooltip。设置抽屉保存和恢复本地参数；图表读 Store 并显示主图 MA/EMA 与单一可切换副图。分时模式读取缓存 GET，点击“刷新分时数据”后 POST、成功时失效该缓存 Query；无缓存或失败时明确显示状态。

- [ ] **Step 4: 运行确认通过。**

Run: `npm test -- --run src/components/charts/technicalIndicators.test.ts src/components/charts/chartPreferenceStore.test.ts src/features/research/workbenchArchive.test.tsx`

Expected: PASS。

### Task 5: 端到端验证

**Files:**
- Modify: `web/e2e/finscope.spec.ts`

- [ ] **Step 1: 写只读页面与显式刷新边界测试。**

```ts
await page.goto('/watchlist/002156.SZ')
expect(apiMethods).toEqual(['GET', 'GET'])
await page.getByRole('button', { name: '刷新分时数据' }).click()
await expect.poll(() => apiMethods.some((item) => item.endsWith('POST /api/v1/stocks/002156.SZ/intraday-bars/refresh'))).toBe(true)
```

- [ ] **Step 2: 运行端到端验收。**

Run: `npm run test:e2e -- --grep "分时|initial load"`

Expected: PASS；未点击刷新时无 Provider POST，点击后仅有一次对应 POST。

## 自检

- 覆盖：Task 1 覆盖日线指标和本地参数；Task 2–3 覆盖真实分时数据、缓存与 API；Task 4 覆盖 A 股视觉、Tooltip 与 UI；Task 5 覆盖“普通页面不访问 Provider”的产品边界。
- 无占位项：全部文件、接口、状态和验证命令均已明确。
- 不改评分/风险/LLM：所有指标均为图表展示计算，未接入评分、研究结论或自动任务。
