import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../components/charts/StockKlineChart', () => ({
  StockKlineChart: ({ tsCode }: { tsCode: string }) => <div data-testid="kline-mock">{tsCode}</div>,
}))

import { WorkbenchPage } from './WorkbenchPage'

const RECENT_KEY = 'finscope.recent_workbench_stocks'

function makeWorkbench(tsCode: string, name: string) {
  return {
    data: {
      identity: { ts_code: tsCode, name, enabled: true },
      market: { state: 'available', latest_data_at: '2026-12-08T15:00:00', bars: [] },
      scorecard: { state: 'available', data: { score: 68, rating: '适度关注', coverage_rate: 0.75, style: 'balanced', factor_scores: { technical: 65, fundamental: 72 }, hard_risk_triggered: false, risk_penalty: 0 }, gaps: [] },
      risk: { state: '未触发', qualified_status: '未发现已验证硬风险熔断，不代表全部风险已核查。', data: null, gaps: [], soft_risk_coverage: [], radar: null },
      financial: { state: 'available', data: null },
      industry: { state: 'available', data: { industry_name: '互联网' } },
      valuation: { state: 'available', data: null },
      verified_events: { state: 'empty', items: [] },
      source_statuses: { state: 'available', items: [] },
      sources: { state: 'available', items: [] },
      provenance: { state: 'complete', missing_source_ids: [] },
    },
    error: null,
  }
}

const server = setupServer(
  http.get(/\/api\/v1\/notifications$/, () => HttpResponse.json({ data: { items: [] }, error: null })),
  http.get(/\/api\/v1\/research-runs\/jobs$/, () => HttpResponse.json({ data: { items: [] }, error: null })),
  http.get(/\/api\/v1\/stocks$/, () => HttpResponse.json({
    data: {
      items: [
        { ts_code: '300750.SZ', name: '宁德时代', enabled: true },
        { ts_code: '002131.SZ', name: '利欧股份', enabled: true },
      ],
    },
    error: null,
  })),
  http.get(/\/api\/v1\/stocks\/screener$/, ({ request }) => {
    const q = new URL(request.url).searchParams.get('q') ?? ''
    const all = [
      { ts_code: '600519.SH', name: '贵州茅台', industry_name: '白酒', latest_price: 1500, change_percent: 1.2, turnover_rate: 0.5, volume: 1000, amount: 1500000, pe_ttm: 22, pb: 8, hot_rank: 1, is_csi300: true, in_watchlist: false, score: 78, rating: '适度关注', coverage_rate: 0.75, hard_risk_triggered: false, risk_penalty: 0, risk_status: { label: '未发现已验证硬风险', tone: 'positive', qualified_wording: '已核查' }, reason: '正常', data_gaps: [], as_of: '2026-12-08' },
      { ts_code: '300750.SZ', name: '宁德时代', industry_name: '电气设备', latest_price: 250, change_percent: 2.1, turnover_rate: 1.1, volume: 2000, amount: 500000, pe_ttm: 12.4, pb: 2.4, hot_rank: 2, is_csi300: true, in_watchlist: true, score: 67, rating: '适度关注', coverage_rate: 0.75, hard_risk_triggered: false, risk_penalty: 0, risk_status: { label: '未发现已验证硬风险', tone: 'positive', qualified_wording: '已核查' }, reason: '正常', data_gaps: [], as_of: '2026-12-08' },
    ]
    const items = q ? all.filter((x) => x.ts_code.includes(q) || x.name.includes(q)) : all
    return HttpResponse.json({
      data: {
        items,
        total: items.length,
        page: 1,
        page_size: 12,
        industries: ['白酒', '电气设备'],
        summary: { total_count: 2, scored_count: 2, eligible_count: 2, strong_count: 0, hard_risk_count: 0, watchlist_count: 1, csi300_count: 2, latest_as_of: '2026-12-08' },
      },
      error: null,
    })
  }),
  http.get(/\/api\/v1\/stocks\/300750\.SZ\/workbench$/, () => HttpResponse.json(makeWorkbench('300750.SZ', '宁德时代'))),
  http.get(/\/api\/v1\/stocks\/002131\.SZ\/workbench$/, () => HttpResponse.json(makeWorkbench('002131.SZ', '利欧股份'))),
  http.get(/\/api\/v1\/stocks\/600519\.SH\/workbench$/, () => HttpResponse.json(makeWorkbench('600519.SH', '贵州茅台'))),
)

function renderWorkbench(initialEntry: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <QueryClientProvider client={client}>
        <Routes>
          <Route path="/workbench" element={<WorkbenchPage />} />
          <Route path="/workbench/:tsCode" element={<WorkbenchPage />} />
        </Routes>
      </QueryClientProvider>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  window.localStorage.clear()
  server.listen({ onUnhandledRequest: 'error' })
})

afterEach(() => {
  cleanup()
  window.localStorage.clear()
  server.resetHandlers()
  server.close()
})

describe('WorkbenchPage root entry and stock switcher', () => {
  it('auto-opens the last studied stock when landing on /workbench', async () => {
    window.localStorage.setItem(RECENT_KEY, JSON.stringify([{ ts_code: '002131.SZ', name: '利欧股份' }]))
    renderWorkbench('/workbench')

    expect(await screen.findByRole('heading', { name: '利欧股份' })).toBeVisible()
  })

  it('auto-opens the first watchlist stock when /workbench has no local recent history', async () => {
    renderWorkbench('/workbench')

    expect(await screen.findByRole('heading', { name: '宁德时代' })).toBeVisible()
  })

  it('switches stocks inside the workbench via search and watchlist popover', async () => {
    renderWorkbench('/workbench/300750.SZ')
    expect(await screen.findByRole('heading', { name: '宁德时代' })).toBeVisible()

    // Open watchlist popover and switch to 利欧股份
    fireEvent.click(screen.getByRole('button', { name: /我的自选/ }))
    const wlLink = await screen.findByRole('link', { name: /利欧股份/ })
    fireEvent.click(wlLink)
    expect(await screen.findByRole('heading', { name: '利欧股份' })).toBeVisible()
  })
})
