import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter } from 'react-router-dom'

import { OverviewPage } from './OverviewPage'
import { isHotStocksResult, isOverview, isScreenerPage, isWarmupStatus } from '../../api/parsers'
import { getOverview } from '../../api/overview'
import { resetDataAdapter } from '../../app/dataBoundary'

const requests: Array<{ method: string; path: string; search: string }> = []

const legacyOverviewPayload = {
  data: {
    scan_scope: '已启用自选股真实缓存',
    csi300_scan: { status: '尚未接通', member_count: 0, cached_count: 0, checked_at: null, as_of: null, error_code: null },
    latest_scheduled_scan: {
      status: 'success',
      completed_at: '2026-07-25T18:00:00',
      reason_code: null,
      scanned_count: 2,
      candidate_count: 1,
    },
    candidates: [{
      ts_code: '600519.SH', name: '贵州茅台', rating: '适度关注', score: 64,
      coverage_rate: 0.6, hard_risk_triggered: false, risk_penalty: 0,
      reason: '数据覆盖率限制；财务数据未覆盖', as_of: '2026-07-25T18:00:00',
      data_gaps: ['财务数据未覆盖'],
      risk_status: {
        label: '硬风险核查未覆盖', tone: 'uncovered',
        qualified_wording: '尚无已保存的硬风险核查快照；数据缺失不代表无风险。',
      },
    }],
    csi300_candidates: [],
    unread_notifications: { count: 2 },
  },
  error: null,
}

const screenerPayload = {
  data: {
    items: [
      {
        ts_code: '600519.SH',
        name: '贵州茅台',
        industry_name: '白酒',
        latest_price: 1520.0,
        change_percent: 2.35,
        turnover_rate: 0.52,
        volume: 12000,
        amount: 1.8e9,
        pe_ttm: 22.1,
        pb: 7.4,
        hot_rank: 2,
        is_csi300: true,
        in_watchlist: true,
        score: 84,
        rating: '强烈看多',
        coverage_rate: 1.0,
        hard_risk_triggered: false,
        risk_penalty: 0,
        risk_status: {
          label: '未发现已验证硬风险熔断',
          tone: 'uncovered',
          qualified_wording: '未发现已验证熔断项，不代表全部风险已核查。',
        },
        reason: '评分卡数据完整',
        data_gaps: [],
        as_of: '2026-12-08T15:00:00',
        technical_score: 82,
        fundamental_score: 88,
        valuation_score: 80,
        technical_rating: '强烈看多',
      },
      {
        ts_code: '300750.SZ',
        name: '宁德时代',
        industry_name: '电池',
        latest_price: 245.5,
        change_percent: 4.82,
        turnover_rate: 1.9,
        volume: 42000,
        amount: 5.2e9,
        pe_ttm: 20.0,
        pb: 4.1,
        hot_rank: 1,
        is_csi300: true,
        in_watchlist: false,
        score: 64,
        rating: '看多',
        coverage_rate: 0.8,
        hard_risk_triggered: false,
        risk_penalty: 0,
        risk_status: {
          label: '硬风险核查未覆盖',
          tone: 'uncovered',
          qualified_wording: '尚无已保存的硬风险核查快照；数据缺失不代表无风险。',
        },
        reason: '事件数据未覆盖',
        data_gaps: ['事件数据未覆盖'],
        as_of: '2026-12-08T15:00:00',
        technical_score: 68,
        fundamental_score: 60,
        valuation_score: null,
        technical_rating: '看多',
      },
    ],
    total: 2,
    page: 1,
    page_size: 50,
    style: 'balanced',
    industries: ['白酒', '电池'],
    summary: {
      total_count: 5312,
      scored_count: 5100,
      eligible_count: 420,
      strong_count: 38,
      hard_risk_count: 112,
      watchlist_count: 1,
      csi300_count: 300,
      latest_as_of: '2026-12-08T15:00:00',
    },
  },
  error: null,
}

const hotPayload = {
  data: {
    items: {
      popularity: [
        {
          category: 'popularity',
          rank: 1,
          ts_code: '300750.SZ',
          name: '宁德时代',
          industry_name: '电池',
          latest_price: 245.5,
          change_percent: 4.82,
          amount: 5.2e9,
          score: 64,
          rating: '适度关注',
          hard_risk_triggered: false,
          risk_label: '硬风险核查未覆盖',
          risk_tone: 'uncovered',
          as_of: '2026-12-08T15:00:00',
        },
      ],
      amount: [],
      gainers: [],
      high_score: [],
    },
  },
  error: null,
}

const warmupReadyPayload = {
  data: {
    state: 'ready',
    stage: 'ready',
    stage_label: '全市场数据已就绪',
    progress_percent: 100,
    data_as_of: '2026-12-08',
    covered_count: 5312,
    total_count: 5312,
    scored_count: 5100,
    started_at: null,
    completed_at: '2026-12-08T15:01:00',
    updated_at: '2026-12-08T15:01:00',
    error_code: null,
  },
  error: null,
}

const server = setupServer(
  http.get(/\/api\/v1\/notifications$/, () => HttpResponse.json({ data: { items: [] }, error: null })),
  http.get(/\/api\/v1\/overview$/, ({ request }) => {
    const url = new URL(request.url)
    requests.push({ method: request.method, path: url.pathname, search: url.search })
    return HttpResponse.json(legacyOverviewPayload)
  }),
  http.get(/\/api\/v1\/operations\/warmup-status$/, ({ request }) => {
    const url = new URL(request.url)
    requests.push({ method: request.method, path: url.pathname, search: url.search })
    return HttpResponse.json(warmupReadyPayload)
  }),
  http.get(/\/api\/v1\/operations\/scoring-strategies$/, ({ request }) => {
    const url = new URL(request.url)
    requests.push({ method: request.method, path: url.pathname, search: url.search })
    return HttpResponse.json({
      data: {
        active_strategy_id: 'attention_v4_a_share_balanced',
        active_policy_version: 'attention-v4-balanced',
        active_fingerprint: '4455667788990011',
        registered_calculators: ['tv_26_v1'],
        strategies: [],
      },
      error: null,
    })
  }),
  http.post(/\/api\/v1\/operations\/scoring-strategies\/activate$/, async ({ request }) => {
    const url = new URL(request.url)
    const body = await request.json() as { strategy_id: string }
    requests.push({ method: request.method, path: url.pathname, search: url.search })
    return HttpResponse.json({
      data: {
        active_strategy_id: body.strategy_id,
        active_policy_version: 'attention-v4-balanced',
        active_fingerprint: '4455667788990011',
        registered_calculators: ['tv_26_v1'],
        strategies: [],
      },
      error: null,
    })
  }),
  http.get(/\/api\/v1\/stocks\/screener$/, ({ request }) => {
    const url = new URL(request.url)
    requests.push({ method: request.method, path: url.pathname, search: url.search })
    return HttpResponse.json(screenerPayload)
  }),
  http.get(/\/api\/v1\/stocks\/hot$/, ({ request }) => {
    const url = new URL(request.url)
    requests.push({ method: request.method, path: url.pathname, search: url.search })
    return HttpResponse.json(hotPayload)
  }),
  http.post(/\/api\/v1\/operations\/warmup$/, ({ request }) => {
    const url = new URL(request.url)
    requests.push({ method: request.method, path: url.pathname, search: url.search })
    return HttpResponse.json({
      data: { operation: 'market_warmup', status: 'queued', error_code: null, details: warmupReadyPayload.data },
      error: null,
    })
  }),
  http.post(/\/api\/v1\/stocks\/watchlist$/, ({ request }) => {
    const url = new URL(request.url)
    requests.push({ method: request.method, path: url.pathname, search: url.search })
    return HttpResponse.json({ data: { ts_code: '300750.SZ', name: '宁德时代', enabled: true }, error: null })
  }),
)

function renderOverview() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<MemoryRouter><QueryClientProvider client={client}><OverviewPage /></QueryClientProvider></MemoryRouter>)
}

beforeEach(() => {
  resetDataAdapter({})
  requests.length = 0
  server.listen({ onUnhandledRequest: 'error' })
})

afterEach(() => {
  cleanup()
  server.resetHandlers()
  server.close()
})

describe('OverviewPage (Full-market zero-button screener)', () => {
  it('validates overview, screener, hot stocks, and warmup parsers', async () => {
    expect(isOverview(legacyOverviewPayload.data)).toBe(true)
    expect(isScreenerPage(screenerPayload.data)).toBe(true)
    expect(isHotStocksResult(hotPayload.data)).toBe(true)
    expect(isWarmupStatus(warmupReadyPayload.data)).toBe(true)
    await expect(getOverview()).resolves.toMatchObject({ scan_scope: '已启用自选股真实缓存' })
  })

  it('removes the three legacy engineering buttons and loads using GET only', async () => {
    renderOverview()

    expect(await screen.findByRole('heading', { name: '全市场个股筛选' })).toBeVisible()
    expect(await screen.findByRole('heading', { name: '人气个股' })).toBeVisible()

    // Old verbose buttons are completely removed from homepage
    expect(screen.queryByRole('button', { name: '根据当前缓存重新计算' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '运行确定性扫描' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '刷新沪深 300 数据' })).not.toBeInTheDocument()

    // Zero POSTs during initial load
    expect(requests.every((r) => r.method === 'GET')).toBe(true)
    expect(requests.some((r) => r.path === '/api/v1/stocks/screener')).toBe(true)
    expect(requests.some((r) => r.path === '/api/v1/stocks/hot')).toBe(true)
    expect(requests.some((r) => r.path === '/api/v1/operations/warmup-status')).toBe(true)
  })

  it('renders four interactive summary metric cards and links full-market stocks to workbench', async () => {
    renderOverview()

    expect(await screen.findByText('全市场覆盖', { selector: '.ant-statistic-title' })).toBeVisible()
    expect(screen.getByText('看多候选', { selector: '.ant-statistic-title' })).toBeVisible()
    expect(screen.getByText('强烈看多', { selector: '.ant-statistic-title' })).toBeVisible()
    expect(screen.getByText('硬风险熔断', { selector: '.ant-statistic-title' })).toBeVisible()

    const table = await screen.findByRole('table', { name: '全市场个股筛选表' })
    expect(table).toBeVisible()
    const links = await screen.findAllByRole('link', { name: /宁德时代.*300750\.SZ/ })
    expect(links[0]).toHaveAttribute('href', '/workbench/300750.SZ')
  })

  it('switches between the three server-cached scoring strategies and persists user selection', async () => {
    renderOverview()
    await screen.findByRole('heading', { name: '全市场个股筛选' })

    expect(screen.queryByText(/技 40/)).not.toBeInTheDocument()
    expect(screen.queryByText(/v4/)).not.toBeInTheDocument()

    fireEvent.click(screen.getByText('短线动量'))
    await waitFor(() =>
      expect(requests.some((r) => r.method === 'GET' && r.path === '/api/v1/stocks/screener' && r.search.includes('style=momentum'))).toBe(true),
    )
    await waitFor(() =>
      expect(requests.some((r) => r.method === 'POST' && r.path === '/api/v1/operations/scoring-strategies/activate')).toBe(true),
    )

    fireEvent.click(screen.getByText('长线价值低波'))
    await waitFor(() =>
      expect(requests.some((r) => r.method === 'GET' && r.path === '/api/v1/stocks/screener' && r.search.includes('style=value'))).toBe(true),
    )
  })

  it('displays live warmup progress bar while backend startup sync is running', async () => {
    server.use(
      http.get(/\/api\/v1\/operations\/warmup-status$/, () =>
        HttpResponse.json({
          data: {
            ...warmupReadyPayload.data,
            state: 'syncing',
            stage: 'valuation_and_events',
            stage_label: '正在一次性计算全市场行业估值分位与硬风险核查…',
            progress_percent: 62,
          },
          error: null,
        }),
      ),
    )

    renderOverview()

    expect(await screen.findByText('正在一次性计算全市场行业估值分位与硬风险核查…')).toBeVisible()
    expect(requests.every((r) => r.method === 'GET')).toBe(true)
  })

  it('dispatches explicit warmup POST only when the subtle refresh icon button is clicked', async () => {
    renderOverview()
    const refreshBtn = await screen.findByRole('button', { name: '同步最新数据' })
    expect(requests.some((r) => r.method === 'POST')).toBe(false)

    fireEvent.click(refreshBtn)
    await waitFor(() =>
      expect(requests.some((r) => r.method === 'POST' && r.path === '/api/v1/operations/warmup')).toBe(true),
    )
  })

  it('limits each hot list to top 10, holds briefly after switching tabs so #1 is clear, and pauses on hover', async () => {
    const makeItems = (category: 'popularity' | 'amount', count: number) =>
      Array.from({ length: count }, (_, idx) => ({
        category,
        rank: idx + 1,
        ts_code: `${category === 'popularity' ? '600' : '300'}${String(100 + idx).padStart(3, '0')}.${category === 'popularity' ? 'SH' : 'SZ'}`,
        name: `${category === 'popularity' ? '人气股' : '成交股'}${idx + 1}`,
        industry_name: '软件服务',
        latest_price: 20 + idx,
        change_percent: 3.5,
        amount: 2e9,
        score: 70,
        rating: '看多',
        hard_risk_triggered: false,
        risk_label: '未发现已验证硬风险熔断',
        risk_tone: 'uncovered',
        as_of: '2026-12-08T15:00:00',
      }))

    server.use(
      http.get(/\/api\/v1\/stocks\/hot$/, () =>
        HttpResponse.json({
          data: {
            items: {
              popularity: makeItems('popularity', 15),
              amount: makeItems('amount', 14),
              gainers: [],
              high_score: [],
            },
          },
          error: null,
        }),
      ),
    )

    renderOverview()
    const viewport = await screen.findByTestId('hot-stocks-marquee')
    expect(viewport).toHaveClass('is-marquee')

    // Strictly capped to top 10 visible items (cloned group is aria-hidden)
    expect(screen.getByRole('link', { name: /人气股1\b/ })).toBeVisible()
    expect(screen.getByRole('link', { name: /人气股10\b/ })).toBeVisible()
    expect(screen.queryByText('人气股11')).not.toBeInTheDocument()

    // Initial hold keeps #1 stationary before scrolling begins
    expect(viewport).toHaveAttribute('data-hold', 'true')
    expect(viewport).toHaveAttribute('data-paused', 'true')

    // After hold elapses, scrolling starts automatically
    await waitFor(() => expect(viewport).toHaveAttribute('data-paused', 'false'), { timeout: 4000 })

    // Hover pauses and mouseLeave resumes
    fireEvent.mouseEnter(viewport)
    expect(viewport).toHaveAttribute('data-paused', 'true')
    fireEvent.mouseLeave(viewport)
    expect(viewport).toHaveAttribute('data-paused', 'false')

    // Switching category resets to a fresh hold so the new #1 is clearly visible before scrolling
    fireEvent.click(screen.getByText('成交额榜'))
    expect(viewport).toHaveAttribute('data-hold', 'true')
    expect(viewport).toHaveAttribute('data-paused', 'true')
    expect(screen.getByRole('link', { name: /成交股1\b/ })).toBeVisible()
    expect(screen.getByRole('link', { name: /成交股10\b/ })).toBeVisible()
    expect(screen.queryByText('成交股11')).not.toBeInTheDocument()
  })

  it('renders safe error state when screener endpoint fails', async () => {
    server.use(
      http.get(/\/api\/v1\/stocks\/screener$/, () =>
        HttpResponse.json({ data: null, error: { code: 'internal_error', message: '服务暂时不可用' } }, { status: 500 }),
      ),
    )
    renderOverview()
    expect(await screen.findByText('选股列表暂时无法加载')).toBeVisible()
  })
})
