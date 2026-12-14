# 免费数据源组合增强与简报前置按需补全 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在零付费接口前提下，通过 Baostock 财务兜底、CNINFO 巨潮官方公告、AKShare 新版资金流兼容与异步简报前置按需补全，显著提升单股简报的数据覆盖率，同时保护东财 `push2` 不被启动预热触发限流。

---

### Task 1: Baostock 免费财务兜底适配器与多级财务刷新链（TDD）
- [x] **Step 1 (RED)**: 新建 `tests/services/test_baostock_financial.py`，验证 Baostock 四表合并解析（含百分比单位换算、前年同期营收同比计算、部分字段缺失保持 `None`、来源可审计、以及 `FinancialRefreshService` 三级回退 `Tushare → AKShare → Baostock`）。
- [x] **Step 2 (GREEN)**: 新建 `src/finscope/services/baostock_financial.py`，更新 `src/finscope/services/financial_refresh.py` 支持多级 `extra_fallbacks`。
- [x] **Step 3 (VERIFY)**: 运行 `.venv\Scripts\python -m pytest tests/services/test_baostock_financial.py tests/test_financial_refresh.py -p no:cacheprovider --basetemp="$env:TEMP\finscope-pytest" -q`。

### Task 2: CNINFO 官方公告回退、AKShare 1.20.45+ 资金流兼容、简报前置补全与防东财限流（TDD）
- [x] **Step 1 (RED)**: 新建 `tests/services/test_free_enrichment_pipeline.py`，验证：
  - `AKShareMarketFactsProvider.fetch_announcements` 在当日公告表为空时回退至 CNINFO 并返回带 URL 的官方公告；
  - `AKShareMoneyFlowAdapter` 支持新版 `stock_fund_flow_individual_hist_em(symbol=..., market=...)` 且兼容旧版；
  - `ActionService.generate_research(ts_code, enrich_if_needed=True)` 在缺失财报与公告时自动补齐财报/公告/软风险并重算评分卡（即便未配 Tushare Token 也能工作）；
  - `FastMarketSyncService._fetch_full_market_spot` 优先调用 `stock_zh_a_spot_tx` 以避免触发东财 `push2` 限流；
  - `_enrich_valuation_from_cached_peers` 基于本地已验证同行估值快照计算可审计行业分位并拒绝超期同行数据。
- [x] **Step 2 (GREEN)**: 更新 `src/finscope/services/akshare_market_facts.py`、`src/finscope/services/technical_research_facts.py`、`src/finscope/services/actions.py`、`src/finscope/services/fast_market_sync.py`、`src/finscope/services/soft_risk_facts.py`、`src/finscope/services/sina_valuation_universe.py`。
- [x] **Step 3 (VERIFY)**: 运行相关单测 + 全量 Python 回归测试。

### Task 3: 重启服务并实测 `002131.SZ` 数据补全与覆盖率提升
- [x] 重启本地 FastAPI，针对 `002131.SZ` 与 `300750.SZ` 实测免费按需刷新（覆盖率由 40% 提升至 75%，热缓存刷新 16.24s）。
