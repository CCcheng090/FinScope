# Peer Valuation Evidence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Generate scoring-safe A-share PE/PB peer percentiles from a unified, source-backed industry universe and a same-date valuation universe.

**Architecture:** The explicit stock refresh persists a Baostock all-market CSRC industry directory before valuation enrichment. Tushare remains the preferred valuation universe; when it is unavailable, the existing Eastmoney universe supplies a separate, same-date evidence snapshot. A percentile is written only with at least ten positive peer values.

**Tech Stack:** Python, Baostock, Eastmoney public endpoint, Tushare, SQLite, pytest.

---

### Task 1: Persist a Baostock all-market industry directory

**Files:**
- Modify: `src/finscope/services/baostock_market_facts.py`
- Test: `tests/test_baostock_market_facts.py`

- [ ] Add a failing test for `fetch_all_industries()` returning source-backed profiles for every valid Baostock row.
- [ ] Implement the method with one login/query/logout cycle; omit malformed rows and retain the CSRC industry name verbatim.
- [ ] Verify the provider test passes.

### Task 2: Use the directory before peer enrichment and allow the audited fallback

**Files:**
- Modify: `src/finscope/services/actions.py`
- Test: `tests/test_tushare_valuation_enrichment.py`

- [ ] Add a failing action test showing a failed Tushare industry-preparation result does not prevent Eastmoney enrichment when the Baostock directory is available.
- [ ] Persist the directory during an explicit refresh, then attempt Tushare enrichment and fall back only to a complete Eastmoney snapshot when Tushare is unavailable.
- [ ] Verify no Provider or LLM call is added to GET routes.

### Task 3: Refresh real cached facts and verify evidence

**Files:**
- No code file required.

- [ ] Trigger an explicit refresh for selected watchlist stocks.
- [ ] Recompute local scorecards only after refreshed facts are persisted.
- [ ] Verify each resulting snapshot contains actual date, industry, method, peer counts and immutable evidence source ID; retain a data gap when the threshold is not met.
