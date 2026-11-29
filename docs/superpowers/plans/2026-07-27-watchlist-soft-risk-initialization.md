# 自选股软风险自动初始化 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新加入自选股后自动初始化三类软风险缓存并通过站内通知反馈。

**Architecture:** `POST /stocks/watchlist` 仅在成功写入自选池后注册 FastAPI 后台任务。任务复用已审计的 `ActionService._refresh_soft_risk_facts`，以 SQLite 通知记录完成或失败；读取 API 仍没有 Provider 调用。

**Tech Stack:** FastAPI BackgroundTasks、Python、SQLite、pytest、React/TypeScript。

---

### Task 1: 后台初始化与通知

**Files:**
- Modify: `src/finscope/api/routers/stocks.py`
- Test: `tests/api/test_stocks.py`

- [x] **Step 1: 写失败测试**

```python
response = api_client.post('/api/v1/stocks/watchlist', json={'ts_code': '000001.SZ', 'name': '平安银行'})
assert response.status_code == 200
assert repository.list_notifications(unread_only=True)[0].category == 'soft_risk'
```

- [x] **Step 2: 实现后台任务**

```python
def initialize_soft_risk_cache(repository, settings, ts_code, name):
    ActionService(repository, settings)._refresh_soft_risk_facts(ts_code)
    repository.add_notification(... category='soft_risk' ...)
```

注册 `background_tasks.add_task(...)`，不得在添加路由中调用 LLM、日线或财务刷新。

- [x] **Step 3: 验证后端**

Run: `$env:PYTHONPATH="$PWD\\src"; python -m pytest tests\\api\\test_stocks.py tests\\api\\test_actions.py -q --basetemp .tmp-watchlist-soft-risk -p no:cacheprovider`

Expected: PASS.

### Task 2: 添加成功提示

**Files:**
- Modify: `web/src/components/ui/ActionButton.tsx`
- Modify: `web/src/features/watchlist/WatchlistPage.tsx`
- Test: `web/src/features/watchlist/watchlist.test.tsx`

- [x] **Step 1: 为 ActionButton 增加可选成功文案并将两处添加按钮设置为“已加入自选池，正在初始化软风险数据。”**
- [x] **Step 2: 运行前端测试、类型检查和构建**

Run: `npm run test -- --run src/features/watchlist/watchlist.test.tsx; npm run typecheck; npm run build`

Expected: PASS.
