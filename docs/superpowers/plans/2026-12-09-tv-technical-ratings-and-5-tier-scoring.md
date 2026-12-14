# TradingView 26 指标技术评级、A 股 5 档多空评级与三风格综合评分 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 落地 TradingView 26 指标技术评级引擎、A 股 5 档多空评级（左绿右红）、可插拔三风格中性收缩综合评分，以及全市场秒切筛选与工作台精简票数摘要，并在本地真实 5,589 只 A 股库重算验收。

---

### Task 1: TradingView 26 指标技术引擎（TDD）
- [x] **Step 1 (RED)**: 新建 `tests/research/test_technical_ratings.py`，验证上升趋势（强烈看多 >75）、下跌趋势（强烈看空 <25）、横盘震荡（中立 45–55）、样本 `<20` 天返回 `None`、60 天窗口自动跳过 100/200 日均线而不编造、250 天窗口跑满全部 26 项指标。
- [x] **Step 2 (GREEN)**: 新建 `src/finscope/research/technical_ratings.py` 实现 11 项震荡指标 + 15 项移动平均线与汇总投票。
- [x] **Step 3 (VERIFY)**: 运行 `tests/research/test_technical_ratings.py`。

### Task 2: 5 档多空评级、可插拔三风格策略与中性收缩评分（TDD）
- [x] **Step 1 (RED)**: 新建 `tests/research/test_five_tier_scoring.py`，验证 5 档阈值（25/45/55/75）、次新股（`<20` 天）被收缩并封顶中立、主升科技股（高技术+低估值）评为「看多」、阴跌白马（低技术+高基本面）收敛至「中立」、三风格（`balanced`/`momentum`/`value`）权重与事件脉冲 `[-15, +15]`、硬风险强制熔断、以及旧 4 档归档向后兼容。
- [x] **Step 2 (GREEN)**: 更新 `src/finscope/research/scoring.py`、`src/finscope/research/__init__.py`、`src/finscope/agents/llm_nodes.py`（扩展 `_RATING_FACT` 正则兼容新旧评级），并同步更新现有断言旧 4 档枚举的单元测试。
- [x] **Step 3 (VERIFY)**: 运行全部 `tests/research/` 及评分边界/叙事回归测试。

### Task 3: SQLite 子分列、三风格动态筛选接口与全市场同步（TDD）
- [x] **Step 1 (RED)**: 扩展 `tests/api/test_screener_and_warmup.py` 与 `tests/storage/test_screener_and_hot_stocks.py`，验证 `GET /api/v1/stocks/screener?style=balanced|momentum|value` 三风格实时重算、按 5 档评级过滤以及子分落库。
- [x] **Step 2 (GREEN)**: 更新 `src/finscope/storage/sqlite.py`、`src/finscope/services/fast_market_sync.py`、`src/finscope/services/actions.py`、`src/finscope/services/read_models.py`、`src/finscope/api/routers/stocks.py`、`src/finscope/api/schemas/stocks.py`。
- [x] **Step 3 (VERIFY)**: 运行 `tests/api/` 与 `tests/storage/`。

### Task 4: 前端 A 股红涨绿跌 5 档仪表盘、精简票数摘要与三风格筛选 UI（TDD）
- [x] **Step 1 (RED)**: 更新 `attentionRatingPresentation.test.ts`、`workbenchArchive.test.tsx`、`overview.test.tsx` 覆盖 5 档左绿右红分段、震荡/均线票数展示（无 26 项明细表）、以及首页三风格切换器。
- [x] **Step 2 (GREEN)**: 更新 `attentionRatingPresentation.ts`、`AttentionRatingGauge.tsx`、`attentionRating.css`、`WorkbenchPage.tsx`、`OverviewPage.tsx`、`StockScreenerTable.tsx`、`HotStocksStrip.tsx`、`web/src/types/api.ts`、`web/src/api/stocks.ts`、`web/src/api/parsers.ts`、`web/src/styles/globals.css`。
- [x] **Step 3 (VERIFY)**: 运行前端 `typecheck / lint / build / vitest`。

### Task 5: 本地全市场 5,589 股重算对比与全量回归验收
- [x] 用新 `attention-v3` 引擎重算 `data/finscope.db` 全市场评分卡与筛选表，实查对比 Top 榜单（确认次新股退出前十、情绪主升股与共振龙头合理排位）；
- [x] 运行全量 Python 测试与前端测试确认 0 失败。
