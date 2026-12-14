# 左侧「研究工作台」导航改造与「系统设置」大模型/Tushare 配置 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 完成后端运行时配置存储/热更新/连接探测 API，前端「系统设置」可视化配置（LLM API Key + 模型 + Tushare Token + 测试连接）以及左侧「自选股」→「研究工作台」导航与工作台内快速切股改造。

---

### Task 1: 后端 `runtime_settings` 存储、合并服务与连接探测 API（TDD）
- [x] **Step 1 (RED)**: 新建 `tests/api/test_runtime_config.py`，验证：
  - `GET /api/v1/operations/runtime-config` 只读返回脱敏掩码，绝不暴露明文 API Key / Tushare Token，且不触发外部调用；
  - `POST /api/v1/operations/runtime-config` 持久化 LLM 与 Tushare 配置至 SQLite，支持留空保留原密钥、显式清除密钥覆盖环境变量、非法 URL/参数返回 422；
  - 保存后热生效（`ActionService` 立即读取新配置，且新建 `create_app` 重启实例后仍保持已保存配置）；
  - `POST /api/v1/operations/runtime-config/test-llm` 与 `POST /api/v1/operations/runtime-config/test-tushare` 支持草稿参数与已保存密钥回退，成功返回延迟毫秒数，失败返回安全中文提示且不泄露密钥。
- [x] **Step 2 (GREEN)**:
  - 在 `src/finscope/storage/sqlite.py` 新增 `runtime_settings` 表与 `get_runtime_settings` / `set_runtime_settings` 方法；
  - 新建 `src/finscope/services/runtime_settings.py`（掩码、配置合并、预设清单、LLM/Tushare 连接测试）；
  - 更新 `src/finscope/api/schemas/operations.py`、`src/finscope/api/routers/operations.py`、`src/finscope/api/routers/actions.py`、`src/finscope/api/main.py`。
- [x] **Step 3 (VERIFY)**: 运行 `.venv\Scripts\python -m pytest tests/api/test_runtime_config.py tests/api/ -p no:cacheprovider --basetemp="$env:TEMP\finscope-pytest" -q`。

### Task 2: 前端「系统设置」页接入 LLM / Tushare 配置与连接测试（TDD）
- [x] **Step 1 (RED)**: 更新 `web/src/features/settings/SettingsPage.test.tsx`，覆盖脱敏状态展示、预设填充、保存 LLM/Tushare 配置、点击「测试大模型连接」与「测试 Tushare 连接」展示探测结果。
- [x] **Step 2 (GREEN)**:
  - 更新 `web/src/types/api.ts`、`web/src/api/parsers.ts`、`web/src/api/operations.ts`；
  - 重构 `web/src/features/settings/SettingsPage.tsx` 与补充 `web/src/styles/globals.css` 样式。
- [x] **Step 3 (VERIFY)**: 运行 `SettingsPage.test.tsx`。

### Task 3: 左侧「自选股」改为「研究工作台」与工作台内快速切股（TDD）
- [x] **Step 1 (RED)**: 更新 `web/src/components/layout/PrimaryNav.test.tsx`、`web/src/app/routes.test.tsx`、`web/src/features/overview/overview.test.tsx`，并补充工作台无参数自动选股与快捷切换测试。
- [x] **Step 2 (GREEN)**:
  - 更新 `web/src/components/layout/PrimaryNav.tsx`、`web/src/App.tsx`、`web/src/features/overview/HotStocksStrip.tsx`、`web/src/features/overview/StockScreenerTable.tsx`、`web/src/features/overview/PriorityCandidateCarousel.tsx`、`web/e2e/finscope.spec.ts`；
  - 新建 `web/src/features/research/WorkbenchStockSwitcher.tsx`、`web/src/features/research/recentWorkbenchStocks.ts` 并集成到 `web/src/features/research/WorkbenchPage.tsx`（保持 `/workbench/:tsCode` 初始只读请求纯净）。
- [x] **Step 3 (VERIFY)**: 运行前端 `npm run typecheck`、`npm test -- --run`、`npm run lint`、`npm run build`。

### Task 4: 全量回归、重启服务与真实接口验收
- [x] 运行全量 Python 测试（`575 passed`）；
- [x] 重启 FastAPI 后端，验证 `/api/v1/operations/runtime-config`、脱敏掩码、前端页面渲染与零密钥泄露。
