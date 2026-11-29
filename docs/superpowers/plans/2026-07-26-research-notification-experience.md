# 研究简报完成通知体验 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用当前页成功弹窗与可读未读的站内通知，替换自选股表格中的通用成功提示，并将顶部通知入口改为悬浮面板。

**Architecture:** 研究简报成功后由后端持久化一条站内通知，并在 action outcome 中返回通知 ID。前端仅当触发按钮仍挂载时显示成功弹窗并标记该通知已读；若用户已离开页面，通知保留未读。顶部栏只读取通知缓存，点击后打开悬浮面板，提供逐条/全部已读和完整通知中心链接。

**Tech Stack:** FastAPI、SQLite、React、TypeScript、Ant Design、TanStack Query、Vitest/MSW。

---

### Task 1: 研究成功的持久化通知

**Files:**
- Modify: `tests/api/test_actions.py`
- Modify: `src/finscope/services/actions.py`

- [ ] **Step 1: 写失败测试。** 调用成功研究后，断言 outcome 含 `notification_id`，并断言 SQLite 有一条未读“深度研究简报已成功生成”通知。
- [ ] **Step 2: 运行定向 pytest，确认在实现前失败。**
- [ ] **Step 3: 成功保存简报后调用 `repository.add_notification`，以 run ID 作为去重键，并返回 ID。**
- [ ] **Step 4: 运行定向 pytest，确认通过。**

### Task 2: 当前页成功弹窗和离页保留通知

**Files:**
- Modify: `web/src/components/ui/ActionButton.tsx`
- Modify: `web/src/api/notifications.ts`
- Modify: `web/src/api/parsers.ts`
- Modify: `web/src/features/watchlist/WatchlistPage.tsx`
- Test: `web/src/features/watchlist/watchlist.test.tsx`

- [ ] **Step 1: 写失败测试。** 成功生成简报后不出现“操作请求已完成”，而调用成功提示和通知已读 API。
- [ ] **Step 2: 运行 Vitest，确认失败。**
- [ ] **Step 3: `ActionButton` 支持关闭通用成功文案，并只在仍挂载时回调；自选股研究动作显示 Ant Design 成功弹窗并标记 outcome 的通知已读。**
- [ ] **Step 4: 运行 Vitest，确认通过。**

### Task 3: 顶部通知悬浮面板

**Files:**
- Modify: `web/src/components/layout/AppShell.tsx`
- Create: `web/src/components/notifications/NotificationPopover.tsx`
- Modify: `web/src/api/notifications.ts`
- Test: `web/src/components/layout/AppShell.test.tsx`
- Modify: `web/src/styles/globals.css`

- [ ] **Step 1: 写失败测试。** 点击顶部通知按钮不导航，弹出通知列表；点击全部已读发送 POST 并失效未读查询；保留“查看全部通知”链接。
- [ ] **Step 2: 运行 Vitest，确认失败。**
- [ ] **Step 3: 用 Ant Design Popover 和 TanStack Query 实现列表、空状态、单条/全部已读、查看全部入口；面板打开才读取通知。**
- [ ] **Step 4: 运行 Vitest，确认通过。**

### Task 4: 验收

**Files:**
- Verify only

- [ ] **Step 1: 运行 `pytest tests/api`。**
- [ ] **Step 2: 运行相关 Vitest、`npm run typecheck`、`npm run lint`、`npm run build`。**
- [ ] **Step 3: 检查失败时不显示成功弹窗、页面加载不触发 LLM、离页时通知仍未读。**
