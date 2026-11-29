# 自选股管理与市场排行榜 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让自选股页面只管理已启用的自选池，并在用户主动操作后展示由 AKShare 刷新、SQLite 缓存的四类市场排行榜。

**Architecture:** 自选股移除只将 `watchlist_entries.enabled` 写为 `false`，不会删除任何日线、评分、来源、通知或研究归档。排行榜通过独立的 FastAPI 读写接口和 SQLite 快照持久化，普通页面加载只读取缓存；唯一可调用 AKShare 的路径是用户点击“刷新排行榜”。

**Tech Stack:** FastAPI、Pydantic、SQLite、AKShare、React、TypeScript、TanStack Query、Vitest/MSW。

---

### Task 1: 自选股移除 API 与前端管理闭环

**Files:**
- Modify: `tests/api/test_stocks.py`
- Modify: `src/finscope/api/routers/stocks.py`
- Modify: `web/src/features/watchlist/watchlist.test.tsx`
- Modify: `web/src/api/client.ts`
- Modify: `web/src/api/stocks.ts`
- Modify: `web/src/features/watchlist/WatchlistPage.tsx`

- [ ] **Step 1: 写后端失败测试** — DELETE 后仅关闭条目，日线缓存计数不变。
- [ ] **Step 2: 运行该测试并确认路由缺失或行为错误。**
- [ ] **Step 3: 实现最小 DELETE 路由，校验代码并用 `enabled=False` 更新条目。**
- [ ] **Step 4: 再运行后端测试，确认通过。**
- [ ] **Step 5: 写前端失败测试** — 初始列表带 `enabled=true`，点击“移除自选”发送 DELETE，且不触发刷新或研究。
- [ ] **Step 6: 运行该测试并确认因缺少动作或请求而失败。**
- [ ] **Step 7: 增加 delete 客户端、API adapter 和页面分离查询：主列表仅 enabled=true，搜索区仅在输入时查询目录。**
- [ ] **Step 8: 运行前端定向测试，确认通过。**

### Task 2: 排行榜缓存领域模型与 API

**Files:**
- Modify: `tests/api/test_actions.py` (或新建 `tests/api/test_market_rankings.py`)
- Modify: `src/finscope/storage/sqlite.py`
- Modify: `src/finscope/services/actions.py`
- Modify: `src/finscope/api/schemas/`
- Modify: `src/finscope/api/routers/actions.py`
- Modify: `src/finscope/api/main.py`（仅在需要注册独立 router 时）

- [ ] **Step 1: 写失败测试** — GET 只读空缓存；POST 用注入的 DataFrame 构建涨幅、跌幅、成交量、成交额各十条并持久化。
- [ ] **Step 2: 运行测试并确认数据模型/接口尚不存在。**
- [ ] **Step 3: 新增 SQLite 排行榜运行记录与条目表、最小 repository 读写接口。**
- [ ] **Step 4: 实现显式刷新服务：只调用一次 `ak.stock_zh_a_spot_em()`，严格验证字段并原子替换缓存；失败保留原缓存且返回安全错误。**
- [ ] **Step 5: 提供 GET 缓存与 POST 刷新 API，普通 GET 不调用 Provider。**
- [ ] **Step 6: 运行后端定向测试，确认通过。**

### Task 3: 排行榜 React 交互与状态

**Files:**
- Modify: `web/src/types/api.ts`
- Modify: `web/src/api/parsers.ts`
- Modify: `web/src/api/actions.ts` 或新增 `web/src/api/marketRankings.ts`
- Modify: `web/src/features/watchlist/watchlist.test.tsx`
- Modify: `web/src/features/watchlist/WatchlistPage.tsx`
- Modify: `web/src/styles/` 中现有页面样式文件（如有必要）

- [ ] **Step 1: 写失败测试** — 页面首屏仅 GET 缓存，点击“刷新排行榜”才 POST；无缓存显示明确空状态；前十项可进入工作台或添加自选。
- [ ] **Step 2: 运行测试并确认失败。**
- [ ] **Step 3: 定义 ViewModel/parser 与 adapter；在自选股列表下加入四个标签页和刷新按钮。**
- [ ] **Step 4: 实现 loading、错误（保留旧缓存）与“数据源不可用”状态。**
- [ ] **Step 5: 运行前端定向测试，确认通过。**

### Task 4: 整体验收

**Files:**
- Verify only

- [ ] **Step 1: 后端完整 API 测试。**
- [ ] **Step 2: 前端相关测试、类型检查、lint 与生产构建。**
- [ ] **Step 3: 对照目标检查：未自动 Provider/LLM、移除保留历史、四榜各前十、非自选不进入主列表、失败不伪造数据。**
