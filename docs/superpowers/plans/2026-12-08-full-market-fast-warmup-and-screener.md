# 全量 A 股极速启动预热与秒开筛选台 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 移除首页三个冗长工程按钮，实现启动后 10~30 秒全量 A 股横截面自动预热与人气个股展示，提供全市场毫秒级分页筛选台、非自选股秒开工作台以及后台异步深度研究简报生成。

**Architecture:** SQLite WAL + 物化宽表 `stock_screener_snapshot` + `hot_stocks` + `research_jobs`；后端新建 `FastMarketSyncService` & `WarmupCoordinator` 通过 FastAPI `lifespan` 单飞自动预热（测试环境关闭）；所有浏览器 GET 保持 100% 本地只读；前端重构 `OverviewPage` 为“极简状态条 + 人气个股带 + 全量分页筛选表”，运维控件下沉至 `OperationsPage`。

**Tech Stack:** Python 3.11、FastAPI、SQLite (WAL)、Tushare/AKShare/Baostock 批量横截面接口、React 18、TypeScript、Ant Design 6、TanStack Query、Vitest、Playwright。

---

### Task 1: SQLite 宽表、人气表、异步研报作业表与批量读写（TDD）
- [x] **Step 1 (RED)**: 新建 `tests/storage/test_screener_and_hot_stocks.py`，覆盖 WAL 模式、宽表批量 upsert、多条件分页筛选排序（< 50ms）、人气榜读写、`latest_daily_bar_dates()` 聚合查询、异步研究任务台账生命周期以及只读旧库容错。
- [x] **Step 2 (GREEN)**: 更新 `src/finscope/storage/sqlite.py` 及 `src/finscope/storage/__init__.py`，落地三张新表、索引与批量读写方法。
- [x] **Step 3 (VERIFY)**: 运行 `.venv\Scripts\python -m pytest tests/storage/test_screener_and_hot_stocks.py tests/test_storage_sqlite.py --basetemp="$env:TEMP\finscope-pytest" -q`。

### Task 2: 横截面全市场极速同步与启动单飞预热（TDD）
- [x] **Step 1 (RED)**: 新建 `tests/services/test_fast_market_sync.py`，以离线假 Provider 验证：T0 仅 1 次 `stock_basic` + 1 次全市场快照 + 1 次人气榜即刷出宽表；T1 仅按交易日横截面拉日线、1 次全市场估值算精确同行分位、1 次业绩预告、TTL 门控批量财报与全市场评分；`WarmupCoordinator` 单飞并发安全与阶段切换。
- [x] **Step 2 (GREEN)**: 更新 `src/finscope/config.py`（新增 `auto_warmup` 配置）并新建 `src/finscope/services/fast_market_sync.py`。
- [x] **Step 3 (VERIFY)**: 运行 `.venv\Scripts\python -m pytest tests/services/test_fast_market_sync.py --basetemp="$env:TEMP\finscope-pytest" -q`。

### Task 3: API 路由、非自选股工作台解绑、后台异步简报与 FastAPI lifespan（TDD）
- [x] **Step 1 (RED)**: 新建 `tests/api/test_screener_and_warmup.py`，验证 `GET /api/v1/stocks/screener`、`GET /api/v1/stocks/hot`、`GET /api/v1/operations/warmup-status`、`POST /api/v1/operations/warmup`、非自选股工作台/刷新/异步生简报（`?async_mode=true`）与 `GET` 零副作用约束。
- [x] **Step 2 (GREEN)**: 更新 `src/finscope/api/main.py`（lifespan 预热接入）、`src/finscope/services/read_models.py`（消除 N+1、宽表筛选与非自选股工作台兼容）、`src/finscope/services/actions.py`（解除自选股硬约束、支持后台异步简报）、以及 `api/routers/` & `api/schemas/`。
- [x] **Step 3 (VERIFY)**: 运行 `.venv\Scripts\python -m pytest tests/api --basetemp="$env:TEMP\finscope-pytest-api" -q`。

### Task 4: 前端首页去按钮化、人气个股带、全量筛选台与异步简报体验（TDD）
- [x] **Step 1 (RED)**: 更新/新建前端单测 `web/src/features/overview/overview.test.tsx`，断言首页不含 3 个旧冗余按钮、正确展示状态条/人气个股带/服务端分页筛选表、支持筛选联动与无感刷新。
- [x] **Step 2 (GREEN)**:
  - 更新 `web/src/types/api.ts`、`web/src/api/parsers.ts`、`web/src/api/stocks.ts`、`web/src/api/operations.ts`、`web/src/api/actions.ts`、`web/src/api/research.ts`。
  - 新建 `web/src/features/overview/WarmupStatusBar.tsx`、`HotStocksStrip.tsx`、`StockScreenerTable.tsx`。
  - 重构 `web/src/features/overview/OverviewPage.tsx`，把低频运维控件迁入 `web/src/features/operations/OperationsPage.tsx`。
  - 更新 `web/src/features/research/WorkbenchPage.tsx`（非自选股加自选按钮 + 异步后台简报状态追踪）。
  - 优化 `web/src/styles/globals.css` 布局样式。
- [x] **Step 3 (VERIFY)**: 运行前端 `npm run typecheck`、`npm test -- --run`、`npm run lint`、`npm run build`。

### Task 5: 全量回归测试与真实启动测速验证
- [x] 运行完整 Python 测试套件（`--basetemp="$env:TEMP\finscope-pytest"`）与前端测试/构建。
- [x] 重启本地 FastAPI + Vite 服务，实测真实启动自动预热耗时、全量筛选响应速度与单股秒开延迟。
