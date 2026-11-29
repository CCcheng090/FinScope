# 市场排行榜行业列 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让排行榜显示随显式刷新冻结的、来源可追溯的真实行业。

**Architecture:** 扩展排行榜领域对象和 SQLite 快照字段。刷新操作在现货榜单计算完成后解析每个唯一股票的行业，GET 端点仅序列化缓存；React 使用 API 字段渲染固定“行业”列。

**Tech Stack:** Python、FastAPI、SQLite、Tushare、AKShare、React、TypeScript、Vitest、pytest。

---

### Task 1: 后端缓存与刷新契约

**Files:**
- Modify: `tests/api/test_market_rankings.py`
- Modify: `src/finscope/services/actions.py`
- Modify: `src/finscope/storage/sqlite.py`
- Modify: `src/finscope/api/schemas/market_rankings.py`
- Modify: `src/finscope/api/routers/actions.py`

- [ ] **Step 1: Write the failing test**

```python
assert cached["items"]["gainers"][0]["industry_name"] == "银行"
assert cached["items"]["gainers"][0]["industry_source"] == "Tushare"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/api/test_market_rankings.py -q`

- [ ] **Step 3: Write minimal implementation**

```python
class MarketRankingItem:
    industry_name: str | None
    industry_source: str | None
    industry_checked_at: datetime | None
```

Add SQLite migration columns, write/read them atomically, resolve a per-refresh industry snapshot from existing cache then Tushare then AKShare, and serialize the fields in the DTO.

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/api/test_market_rankings.py -q`

### Task 2: React 数据契约与表格

**Files:**
- Modify: `web/src/types/api.ts`
- Modify: `web/src/api/parsers.ts`
- Modify: `web/src/features/watchlist/watchlist.test.tsx`
- Modify: `web/src/features/watchlist/WatchlistPage.tsx`

- [ ] **Step 1: Write the failing test**

```tsx
expect(await screen.findByRole('columnheader', { name: '行业' })).toBeVisible()
expect(screen.getByText('白酒')).toBeVisible()
expect(screen.getByText('未覆盖')).toBeVisible()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npm test -- --run src/features/watchlist/watchlist.test.tsx`

- [ ] **Step 3: Write minimal implementation**

```tsx
<th>行业</th>
<td>{item.industry_name ?? '未覆盖'}</td>
```

Extend the TypeScript API type and runtime parser with nullable industry fields.

- [ ] **Step 4: Run test to verify it passes**

Run: `npm test -- --run src/features/watchlist/watchlist.test.tsx`

### Task 3: 全量验证

**Files:** no production changes

- [ ] **Step 1: Run backend validation**

Run: `python -m pytest tests/api/test_market_rankings.py -q`

- [ ] **Step 2: Run frontend validation**

Run: `npm run typecheck; npm run lint; npm run build`

- [ ] **Step 3: Check source boundaries**

Run: `python -m pytest tests/api/test_get_no_side_effects.py tests/api/test_market_rankings.py -q`
