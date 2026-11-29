# Remove Secondary Navigation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the “研究空间” secondary navigation column from every React page and expand the content area into its space.

**Architecture:** Make `AppShell` a single, invariant two-column shell containing only `PrimaryNav` and `workspace`. Remove obsolete caller props and CSS so the removed navigation cannot be re-enabled accidentally.

**Tech Stack:** React 18, TypeScript, Testing Library, Vitest, CSS Grid

---

### Task 1: Lock The Layout Contract

**Files:**
- Create: `web/src/components/layout/AppShell.test.tsx`
- Test: `web/src/components/layout/AppShell.test.tsx`

- [ ] Add a test that renders `AppShell` in `MemoryRouter` and asserts the primary navigation and content remain while “研究空间”, its three links, and `aside[aria-label="当前页面导航"]` are absent.
- [ ] Run `npm run test -- --run src/components/layout/AppShell.test.tsx` from `web` and confirm it fails because the secondary navigation is still rendered.

### Task 2: Remove The Secondary Navigation

**Files:**
- Modify: `web/src/components/layout/AppShell.tsx`
- Modify: `web/src/features/overview/OverviewPage.tsx`
- Modify: `web/src/features/research/WorkbenchPage.tsx`
- Modify: `web/src/features/research/ArchivePage.tsx`
- Modify: `web/src/features/watchlist/WatchlistPage.tsx`
- Modify: `web/src/features/operations/OperationsPage.tsx`
- Modify: `web/src/styles/globals.css`

- [ ] Remove `eyebrow`, `secondaryLinks`, defaults, conditional rendering, and `app-shell--without-secondary` from `AppShell`.
- [ ] Remove obsolete props from all callers.
- [ ] Change `.app-shell` to `grid-template-columns: var(--rail-width) minmax(0, 1fr)` and delete obsolete secondary-navigation selectors.
- [ ] Re-run the focused test and confirm it passes.

### Task 3: Verify The Frontend

**Files:**
- Verify: `web/src/**/*`

- [ ] Run `npm run test -- --run`.
- [ ] Run `npm run typecheck`.
- [ ] Run `npm run lint`.
- [ ] Run `npm run build`.
- [ ] Confirm searches find no remaining `secondaryLinks`, `secondary-nav`, `app-shell--without-secondary`, or “研究空间” in production frontend code.
