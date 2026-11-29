# 沪深 300 真实缓存扫描与候选自动滚动 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 接入可审计的沪深 300 成分股目录与本地缓存扫描，并为优先研究候选提供可暂停的自动横向滚动。

**Architecture:** 后端以独立 `csi300_constituents` 目录表和 `Csi300CacheScanService` 管理真实成分股与缓存覆盖，复用现有确定性评分函数但不复用自选股候选投影。前端仅读取扩展后的 Overview DTO 和显式 POST 操作结果；自动移动仅在现有滚动组件内部实现。

**Tech Stack:** FastAPI、SQLite、AKShare、React、TypeScript、Vitest、pytest。

---

### Task 1: 自动候选滚动的失败测试与实现

**Files:**
- Modify: `web/src/features/overview/PriorityCandidateCarousel.tsx`
- Modify: `web/src/features/overview/PriorityCandidateCarousel.test.tsx`
- Modify: `web/src/styles/globals.css`

- [ ] 写失败测试：溢出轨道在 rAF 后移动；悬停和键盘焦点暂停；减少动态效果不启动 rAF；暂停按钮有 `aria-pressed`；滚轮边界不阻止页面。
- [ ] 运行 `npm test -- --run src/features/overview/PriorityCandidateCarousel.test.tsx`，确认自动行为缺失而失败。
- [ ] 以 `requestAnimationFrame` 实现 28px/s 的边界反向移动，清理动画帧和 media-query 监听；不复制链接，不添加 `aria-live`。
- [ ] 运行定向测试，确认通过。

### Task 2: 沪深 300 目录存储与来源适配器

**Files:**
- Modify: `src/finscope/storage/sqlite.py`
- Create: `src/finscope/services/csi300_universe.py`
- Create: `tests/services/test_csi300_universe.py`

- [ ] 写失败测试：规范化中证目录字段到 `.SZ/.SH` 代码；保存 300 个唯一成分股及可解析来源；不合法或空目录不覆盖旧目录。
- [ ] 实现 `Csi300UniverseProvider.fetch()`：优先 `akshare.index_stock_cons_csindex("000300")`，备用 `index_stock_cons("000300")`；每个成功目录写入 `SourceReference`。
- [ ] 在 SQLite 建立 `csi300_constituents`，提供 replace/list/latest-status 方法；原子替换只在新目录完整且 300 个唯一证券时发生。
- [ ] 运行 `pytest tests/services/test_csi300_universe.py -q`。

### Task 3: 缓存扫描操作、概览投影与 API

**Files:**
- Create: `src/finscope/services/csi300_scan.py`
- Modify: `src/finscope/services/actions.py`
- Modify: `src/finscope/api/routers/actions.py`
- Modify: `src/finscope/services/read_models.py`
- Modify: `src/finscope/api/schemas/overview.py`
- Modify: `tests/api/test_overview.py`
- Create: `tests/services/test_csi300_scan.py`

- [ ] 写失败测试：无目录返回未接通；有目录时仅扫描成员中的新鲜 SQLite 日线，未缓存成员计数为未覆盖；不得调用 Provider 或 LLM。
- [ ] 实现用户 POST `/scans/csi300/cache`：先显式更新目录，再从本地缓存建立确定性评分；不创建自选股通知；返回成员数、缓存覆盖数、候选数和安全错误码。
- [ ] 扩展 Overview 为独立 `csi300_scan` 状态和 `csi300_candidates`，仅当本地目录可验证时输出；现有 `candidates` 保持自选股语义。
- [ ] 运行相关 pytest 与 API 测试。

### Task 4: 前端真实状态与手动入口

**Files:**
- Modify: `web/src/types/api.ts`
- Modify: `web/src/api/parsers.ts`
- Modify: `web/src/api/actions.ts`
- Modify: `web/src/features/overview/OverviewPage.tsx`
- Modify: `web/src/features/overview/overview.test.tsx`

- [ ] 写失败测试：未接通不渲染沪深300卡片；已接入但候选为空显示缓存不足空态；显式点击后才 POST `/scans/csi300/cache`。
- [ ] 增加“同步沪深 300 并扫描缓存”按钮和状态说明；卡片只接收 `csi300_candidates`，自选股卡片保持独立。
- [ ] 运行定向 Vitest。

### Task 5: 集成验收

- [ ] 运行 `pytest -q`、`npm test -- --run --reporter=dot` 与 `npm run build`。
- [ ] 手动触发一次沪深 300 目录同步；验证页面显示实际成分股数量、缓存覆盖数和来源状态，不把缺失写成无风险。
