import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter } from 'react-router-dom'

import { OverviewPage } from './OverviewPage'
import { isOverview } from '../../api/parsers'
import { getOverview } from '../../api/overview'
import { resetDataAdapter } from '../../app/dataBoundary'

const requests: Array<{ method: string; path: string }> = []

const payload = {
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

const csi300RefreshRun = {
  run_id: 'csi300-refresh-20260728-001',
  status: 'completed',
  total_count: 300,
  succeeded_count: 300,
  partial_count: 0,
  failed_count: 0,
  skipped_count: 0,
  error_code: null,
  created_at: '2026-07-28T09:00:00',
  started_at: null,
  completed_at: null,
  updated_at: '2026-07-28T09:00:00',
}

const server = setupServer(
  http.get(/\/api\/v1\/notifications$/, () => HttpResponse.json({ data: { items: [] }, error: null })),
  http.get(/\/api\/v1\/overview$/, ({ request }) => {
    requests.push({ method: request.method, path: new URL(request.url).pathname })
    return HttpResponse.json(payload)
  }),
  http.post(/\/api\/v1\/scans\/cache\/recompute$/, ({ request }) => {
    requests.push({ method: request.method, path: new URL(request.url).pathname })
    return HttpResponse.json({ data: { operation: 'cache_recompute', status: 'succeeded', error_code: null, details: { scanned_count: 1, candidate_count: 0, notifications_created: 0 } }, error: null })
  }),
  http.get(/\/api\/v1\/operations\/csi300-refresh\/latest$/, ({ request }) => {
    requests.push({ method: request.method, path: new URL(request.url).pathname })
    return HttpResponse.json({ data: { latest_csi300_refresh: csi300RefreshRun }, error: null })
  }),
  http.post(/\/api\/v1\/scans\/csi300\/refresh$/, ({ request }) => {
    requests.push({ method: request.method, path: new URL(request.url).pathname })
    return HttpResponse.json({ data: { operation: 'csi300_cache_refresh', status: 'queued', error_code: null, details: { run_id: csi300RefreshRun.run_id } }, error: null })
  }),
  http.post(/\/api\/v1\/scans\/csi300\/refresh\/[^/]+\/resume$/, ({ request }) => {
    requests.push({ method: request.method, path: new URL(request.url).pathname })
    return HttpResponse.json({ data: { operation: 'csi300_cache_refresh_resume', status: 'queued', error_code: null, details: { run_id: csi300RefreshRun.run_id } }, error: null })
  }),
  http.post(/\/api\/v1\/scans\/csi300\/refresh\/[^/]+\/stop$/, ({ request }) => {
    requests.push({ method: request.method, path: new URL(request.url).pathname })
    return HttpResponse.json({ data: { operation: 'csi300_cache_refresh_stop', status: 'stopped', error_code: null, details: { run_id: csi300RefreshRun.run_id } }, error: null })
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
  resetDataAdapter({})
  cleanup()
  server.resetHandlers()
  server.close()
})

describe('OverviewPage', () => {
  it('accepts the valid overview fixture at the route parser boundary', () => {
    expect(isOverview(payload.data)).toBe(true)
  })

  it('accepts the valid overview fixture through the API wrapper', async () => {
    await expect(getOverview()).resolves.toMatchObject({ scan_scope: '已启用自选股真实缓存' })
  })

  it('shows the actual cache scope and keeps CSI 300 explicitly uncovered', async () => {
    renderOverview()
    expect(await screen.findByText('已启用自选股真实缓存')).toBeVisible()
    expect(screen.getByText('尚未接通')).toBeVisible()
  })

  it('uses GET only while loading the overview and existing CSI 300 refresh state', async () => {
    renderOverview()
    await screen.findByText('已启用自选股真实缓存')
    await screen.findByText('刷新沪深 300 数据')
    expect(requests.every((request) => request.method === 'GET')).toBe(true)
    expect(requests).toContainEqual({ method: 'GET', path: '/api/v1/overview' })
    expect(requests).toContainEqual({ method: 'GET', path: '/api/v1/operations/csi300-refresh/latest' })
  })

  it('starts the CSI 300 data refresh only after an explicit click', async () => {
    renderOverview()
    await screen.findByRole('button', { name: '刷新沪深 300 数据' })
    expect(requests.some((request) => request.method === 'POST')).toBe(false)

    fireEvent.click(screen.getByRole('button', { name: '刷新沪深 300 数据' }))

    await waitFor(() => expect(requests).toContainEqual({ method: 'POST', path: '/api/v1/scans/csi300/refresh' }))
    await waitFor(() => expect(requests.filter((request) => request.path === '/api/v1/operations/csi300-refresh/latest')).toHaveLength(2))
  })

  it('polls an active CSI 300 refresh through the status GET endpoint only', async () => {
    server.use(http.get(/\/api\/v1\/operations\/csi300-refresh\/latest$/, ({ request }) => {
      requests.push({ method: request.method, path: new URL(request.url).pathname })
      return HttpResponse.json({ data: { latest_csi300_refresh: { ...csi300RefreshRun, status: 'running', succeeded_count: 12, updated_at: '2026-07-28T09:05:00' } }, error: null })
    }))

    renderOverview()
    await screen.findByText('正在刷新')
    await waitFor(() => expect(requests.filter((request) => request.path === '/api/v1/operations/csi300-refresh/latest')).toHaveLength(2), { timeout: 6_500 })

    expect(requests.every((request) => request.method === 'GET')).toBe(true)
  }, 7_000)

  it('does not expose the removed CSI 300 cache scan action', async () => {
    renderOverview()

    await screen.findByText('已启用自选股真实缓存')
    expect(screen.queryByRole('button', { name: '同步沪深 300 并扫描缓存' })).not.toBeInTheDocument()
    expect(requests.every((request) => request.method === 'GET')).toBe(true)
  })

  it('removes the watchlist priority carousel while keeping the candidate table', async () => {
    renderOverview()

    expect(await screen.findByRole('table', { name: '候选股票表' })).toBeVisible()
    expect(screen.queryByRole('heading', { name: '自选股 · 优先研究候选' })).not.toBeInTheDocument()
  })

  it('recalculates from current cache only after an explicit user click', async () => {
    renderOverview()
    await screen.findByText('已启用自选股真实缓存')
    fireEvent.click(screen.getByRole('button', { name: '根据当前缓存重新计算' }))
    await waitFor(() => expect(requests).toContainEqual({ method: 'POST', path: '/api/v1/scans/cache/recompute' }))
  })

  it('derives the four candidate summary cards from the returned cache candidates', async () => {
    renderOverview()
    expect(await screen.findByText('新增候选')).toBeVisible()
    expect(screen.getByText('强烈关注')).toBeVisible()
    expect(screen.getByText('评级发生变化')).toBeVisible()
    expect(screen.getByText('硬风险熔断')).toBeVisible()
  })

  it('links each candidate to its canonical encoded workbench route', async () => {
    renderOverview()
    const candidateTable = await screen.findByRole('region', { name: '候选股票' })
    expect(within(candidateTable).getByRole('link', { name: /贵州茅台.*600519\.SH/ })).toHaveAttribute('href', '/watchlist/600519.SH')
  })

  it('uses the same indigo rating color as the attention gauge for an attention candidate', async () => {
    renderOverview()

    const rating = await screen.findByText('适度关注', { selector: '.candidate-rating' })
    expect(rating).toHaveClass('candidate-rating')
    expect(rating).toHaveStyle('--candidate-rating-color: #5876D8')
  })

  it('renders backend-provided risk semantics verbatim even when data gaps would suggest another browser tone', async () => {
    renderOverview()
    expect(await screen.findByText('财务数据未覆盖')).toBeVisible()
    expect(screen.getByText('硬风险核查未覆盖', { selector: '.status-badge' })).toBeVisible()
    expect(screen.getByText('尚无已保存的硬风险核查快照；数据缺失不代表无风险。')).toBeVisible()
    expect(screen.getByText('硬风险核查未覆盖', { selector: '.status-badge' })).toHaveClass('status-badge--uncovered')
  })

  it('explains an empty cache without inserting demo data', async () => {
    server.use(http.get(/\/api\/v1\/overview$/, () => HttpResponse.json({
      data: { ...payload.data, candidates: [], latest_scheduled_scan: null, unread_notifications: { count: 0 } }, error: null,
    })))
    renderOverview()
    expect(await screen.findByText('当前没有可展示的真实缓存候选')).toBeVisible()
    expect(screen.queryByRole('region', { name: /优先研究候选/ })).not.toBeInTheDocument()
  })

  it('honestly explains a connected CSI 300 universe with no eligible cached candidates', async () => {
    server.use(http.get(/\/api\/v1\/overview$/, () => HttpResponse.json({
      data: {
        ...payload.data,
        csi300_scan: { ...payload.data.csi300_scan, status: '已接入，缓存覆盖 6/300', member_count: 300, cached_count: 6 },
        csi300_candidates: [],
      },
      error: null,
    })))

    renderOverview()

    expect(await screen.findByText('沪深 300 已接入，但当前真实缓存中暂无符合条件的优先研究候选')).toBeVisible()
    expect(screen.getByText('缓存覆盖 6/300；缺失不代表低分或无风险')).toBeVisible()
    expect(screen.queryByRole('heading', { name: '自选股 · 优先研究候选' })).not.toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: '沪深 300 · 优先研究候选' })).not.toBeInTheDocument()
  })

  it('keeps the CSI 300 priority carousel when verified candidates are available', async () => {
    server.use(http.get(/\/api\/v1\/overview$/, () => HttpResponse.json({
      data: {
        ...payload.data,
        csi300_scan: { ...payload.data.csi300_scan, status: '已接入，缓存覆盖 6/300', member_count: 300, cached_count: 6 },
        csi300_candidates: payload.data.candidates,
      },
      error: null,
    })))

    renderOverview()

    expect(await screen.findByRole('heading', { name: '沪深 300 · 优先研究候选' })).toBeVisible()
    expect(screen.queryByRole('heading', { name: '自选股 · 优先研究候选' })).not.toBeInTheDocument()
    expect(screen.getByRole('table', { name: '候选股票表' })).toBeVisible()
  })

  it('does not claim a fresh CSI 300 connection when refresh failed but an old directory remains', async () => {
    server.use(http.get(/\/api\/v1\/overview$/, () => HttpResponse.json({
      data: {
        ...payload.data,
        csi300_scan: { ...payload.data.csi300_scan, status: '来源不可用', member_count: 300, cached_count: 6, error_code: 'source_unavailable' },
        csi300_candidates: [],
      },
      error: null,
    })))

    renderOverview()

    expect(await screen.findByText('沪深 300 来源暂不可用，已保留上次目录与缓存状态')).toBeVisible()
    expect(screen.queryByText('沪深 300 已接入，但当前真实缓存中暂无符合条件的优先研究候选')).not.toBeInTheDocument()
  })

  it('renders a safe load failure state', async () => {
    server.use(http.get(/\/api\/v1\/overview$/, () => HttpResponse.json({
      data: null, error: { code: 'internal_error', message: '服务暂时不可用' },
    }, { status: 500 })))
    renderOverview()
    expect(await screen.findByText('概览暂时无法加载')).toBeVisible()
  })

  it('rejects a malformed nested overview DTO instead of rendering untrusted fields', async () => {
    server.use(http.get(/\/api\/v1\/overview$/, () => HttpResponse.json({
      data: { ...payload.data, candidates: [{ ...payload.data.candidates[0], risk_status: 'not-an-object' }] }, error: null,
    })))
    renderOverview()
    expect(await screen.findByText('概览暂时无法加载')).toBeVisible()
  })

  it.each([
    ['candidate score', (data: typeof payload.data) => ({ ...data, candidates: [{ ...data.candidates[0], score: '64' }] })],
    ['candidate coverage', (data: typeof payload.data) => ({ ...data, candidates: [{ ...data.candidates[0], coverage_rate: null }] })],
    ['candidate gaps', (data: typeof payload.data) => ({ ...data, candidates: [{ ...data.candidates[0], data_gaps: [99] }] })],
    ['risk tone', (data: typeof payload.data) => ({ ...data, candidates: [{ ...data.candidates[0], risk_status: { ...data.candidates[0].risk_status, tone: 'unknown' } }] })],
    ['CSI 300 status', (data: typeof payload.data) => ({ ...data, csi300_scan: { status: 5 } })],
    ['scheduled scan count', (data: typeof payload.data) => ({ ...data, latest_scheduled_scan: { ...data.latest_scheduled_scan, scanned_count: '2' } })],
    ['unread count', (data: typeof payload.data) => ({ ...data, unread_notifications: { count: '2' } })],
  ])('rejects malformed %s at the overview parser boundary', (_name, malformed) => {
    expect(isOverview(malformed(payload.data))).toBe(false)
  })

  it('passes the React Query abort signal to the delayed MSW request when unmounted', async () => {
    let requestSignal: AbortSignal | undefined
    server.use(http.get(/\/api\/v1\/overview$/, async ({ request }) => {
      requestSignal = request.signal
      await new Promise((resolve) => setTimeout(resolve, 80))
      return HttpResponse.json(payload)
    }))
    const view = renderOverview()
    await waitFor(() => expect(requestSignal).toBeDefined())
    view.unmount()
    await waitFor(() => expect(requestSignal?.aborted).toBe(true))
  })
})
