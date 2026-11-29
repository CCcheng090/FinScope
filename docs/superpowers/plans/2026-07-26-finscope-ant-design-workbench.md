# FinScope Ant Design Workbench Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver an auditable, desktop-first FinScope React research workbench with the requested five routes while preserving FastAPI-owned research facts.

**Architecture:** A themed Ant Design shell wraps route pages. Query adapters transform FastAPI envelopes into narrow ViewModels; API mode never manufactures absent research facts. Zustand stores only local display preferences and filters. Charts receive saved bars or render a qualified unavailable state.

**Tech Stack:** React, TypeScript, Vite, Ant Design, TanStack Query, Zustand, ECharts, Lightweight Charts, Vitest, Testing Library, Playwright.

---

### Task 1: Foundation, Theme, Routes, and Data Boundary

**Files:**
- Modify: `web/package.json`, `web/src/main.tsx`, `web/src/App.tsx`, `web/src/types/api.ts`
- Create: `web/src/app/*`, `web/src/components/layout/*`, `web/src/state/*`, `web/src/api/adapters/*`
- Test: `web/src/app/*.test.tsx`, `web/src/api/adapters/*.test.ts`

- [ ] Write failing tests proving the five routes render a shared shell and API-mode unavailable fields remain unavailable.
- [ ] Install requested UI/chart/state dependencies without API keys.
- [ ] Implement Ant Design theme tokens, global shell, route redirects, Zustand UI state and adapter mode boundary.
- [ ] Run focused tests and typecheck.

### Task 2: Candidates, Notifications, and Settings

**Files:**
- Modify/Create: `web/src/features/candidates/*`, `web/src/features/notifications/*`, `web/src/features/settings/*`, `web/src/components/ui/*`
- Test: matching `*.test.tsx`

- [ ] Write failing tests for a candidate table showing backend rating/coverage/risk, explicit scan action, notification read action and visible unavailable CSI-300 state.
- [ ] Implement Ant Design cards, table, filters, action feedback, notification list and operational settings based on Query adapters.
- [ ] Verify focused tests pass without GET-triggered mutations.

### Task 3: Single Stock Workbench

**Files:**
- Modify/Create: `web/src/features/workbench/*`, `web/src/components/charts/*`, `web/src/components/research/*`
- Test: matching `*.test.tsx`

- [ ] Write failing tests for cached K-line fallback, ScoreCard fact display, explicit refresh/research controls and data-insufficient panels.
- [ ] Implement Lightweight Charts K-line/MA/volume, ECharts risk/peer panels with qualified unavailable state, and evidence drawer.
- [ ] Verify focused tests, desktop page screenshot and typecheck.

### Task 4: Structured Brief

**Files:**
- Modify/Create: `web/src/features/briefs/*`, `web/src/components/research/*`
- Test: matching `*.test.tsx`

- [ ] Write failing tests for frozen brief facts, Bull/Bear/Manager rendering, source metadata and unavailable snapshots.
- [ ] Implement the audit-first brief view, evidence drawer and Markdown export from frozen data only.
- [ ] Verify focused tests and desktop screenshot.

### Task 5: Integration and Acceptance

**Files:**
- Modify: only files needed for integration defects
- Test: `web/e2e/*`, all `web/src/**/*.test.*`

- [ ] Run all tests, typecheck, lint, production build and Playwright.
- [ ] Capture 1440px and 1600px screenshots of three core routes using the live API state; report unavailable panels rather than creating facts.
- [ ] Audit that source IDs, status labels and explicit POST-only operations remain intact.
