import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter } from 'react-router-dom'
import { message } from 'antd'

import { WatchlistPage } from './WatchlistPage'

const calls: Array<{ method: string; path: string }> = []
const server = setupServer(
  http.get(/\/api\/v1\/stocks$/, ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { items: [{ ts_code: '600519.SH', name: '贵州茅台', enabled: true }] }, error: null }) }),
  http.post(/\/api\/v1\/stocks\/600519\.SH\/refresh$/, ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { operation: 'refresh', status: 'succeeded', error_code: null, details: {} }, error: null }) }),
  http.post(/\/api\/v1\/stocks\/600519\.SH\/research-runs$/, ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { operation: 'research', status: 'succeeded', error_code: null, details: { run_id: 'run-1' } }, error: null }) }),
  http.post(/\/api\/v1\/stocks\/watchlist$/, async ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); expect(await request.json()).toMatchObject({ ts_code: '000001.SZ', name: '平安银行' }); return HttpResponse.json({ data: { ts_code: '000001.SZ', name: '平安银行', enabled: true }, error: null }) }),
  http.delete(/\/api\/v1\/stocks\/600519\.SH\/watchlist$/, ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { ts_code: '600519.SH', name: '贵州茅台', enabled: false }, error: null }) }),
  http.get(/\/api\/v1\/market-rankings$/, ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { state: '数据缺失', source: 'AKShare', checked_at: null, error_code: null, items: { gainers: [], losers: [], volume: [], amount: [] } }, error: null }) }),
  http.get(/\/api\/v1\/notifications$/, ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { items: [] }, error: null }) }),
)

function renderPage(strict = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const page = <MemoryRouter><QueryClientProvider client={client}><WatchlistPage /></QueryClientProvider></MemoryRouter>
  return { client, ...render(strict ? <StrictMode>{page}</StrictMode> : page) }
}
beforeEach(() => { calls.length = 0; server.listen({ onUnhandledRequest: 'error' }) })
afterEach(() => { cleanup(); server.resetHandlers(); server.close() })

describe('WatchlistPage', () => {
  it('searches the local directory and adds a selected stock only after an explicit click', async () => {
    const user = userEvent.setup()
    server.use(http.get(/\/api\/v1\/stocks$/, ({ request }) => {
      const url = new URL(request.url)
      calls.push({ method: request.method, path: url.pathname })
      return HttpResponse.json({ data: { items: url.searchParams.get('enabled') === 'true' ? [] : [{ ts_code: '000001.SZ', name: '平安银行', enabled: false }] }, error: null })
    }))
    renderPage()
    await user.type(screen.getByRole('textbox', { name: '股票名称或代码' }), '平安')
    await screen.findByText('平安银行')
    expect(calls).toContainEqual({ method: 'GET', path: '/api/v1/stocks' })
    expect(calls).not.toContainEqual({ method: 'POST', path: '/api/v1/stocks/watchlist' })
    await user.click(screen.getByRole('button', { name: '添加到自选股' }))
    await waitFor(() => expect(calls).toContainEqual({ method: 'POST', path: '/api/v1/stocks/watchlist' }))
    expect(await screen.findByText('已加入自选池，正在初始化软风险数据。')).toBeVisible()
  })

  it('does not mutate on loading and refresh does not call the research endpoint', async () => {
    const user = userEvent.setup()
    renderPage()
    expect(await screen.findByText('贵州茅台')).toBeVisible()
    expect(calls).toContainEqual({ method: 'GET', path: '/api/v1/stocks' })
    expect(calls).not.toContainEqual({ method: 'POST', path: '/api/v1/market-rankings/refresh' })
    await user.click(screen.getByRole('button', { name: '强制刷新数据' }))
    await waitFor(() => expect(calls).toContainEqual({ method: 'POST', path: '/api/v1/stocks/600519.SH/refresh' }))
    expect(calls).not.toContainEqual({ method: 'POST', path: '/api/v1/stocks/600519.SH/research-runs' })
  })

  it('loads only enabled watchlist entries and removes one only after an explicit click', async () => {
    const user = userEvent.setup()
    server.use(http.get(/\/api\/v1\/stocks$/, ({ request }) => {
      const url = new URL(request.url)
      calls.push({ method: request.method, path: `${url.pathname}${url.search}` })
      expect(url.searchParams.get('enabled')).toBe('true')
      return HttpResponse.json({ data: { items: [{ ts_code: '600519.SH', name: '贵州茅台', enabled: true }] }, error: null })
    }))
    renderPage()

    expect(await screen.findByText('贵州茅台')).toBeVisible()
    expect(calls).toContainEqual({ method: 'GET', path: '/api/v1/stocks?enabled=true' })
    expect(calls).not.toContainEqual({ method: 'DELETE', path: '/api/v1/stocks/600519.SH/watchlist' })

    await user.click(screen.getByRole('button', { name: '移除自选' }))
    await waitFor(() => expect(calls).toContainEqual({ method: 'DELETE', path: '/api/v1/stocks/600519.SH/watchlist' }))
    expect(calls).not.toContainEqual({ method: 'POST', path: '/api/v1/stocks/600519.SH/refresh' })
    expect(calls).not.toContainEqual({ method: 'POST', path: '/api/v1/stocks/600519.SH/research-runs' })
  })

  it('invalidates the exact refresh and research projections only after their successful actions', async () => {
    const user = userEvent.setup()
    const { client } = renderPage()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    await screen.findByText('贵州茅台')
    await user.click(screen.getByRole('button', { name: '强制刷新数据' }))
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ['workbench', '600519.SH'] }))
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['health'] })
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['research-runs'] })

    invalidate.mockClear()
    await user.click(screen.getByRole('button', { name: '生成深度研究简报' }))
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ['research-runs'] }))
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['research-run', 'run-1'] })
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['stocks'] })
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['overview'] })
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['health'] })
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['workbench', '600519.SH'] })
  })

  it('shows a research-success popup and marks its completion notification read on the current page', async () => {
    const user = userEvent.setup()
    const success = vi.spyOn(message, 'success').mockImplementation(() => undefined as never)
    server.use(
      http.post(/\/api\/v1\/stocks\/600519\.SH\/research-runs$/, ({ request }) => {
        calls.push({ method: request.method, path: new URL(request.url).pathname })
        return HttpResponse.json({ data: { operation: 'research', status: 'succeeded', error_code: null, details: { run_id: 'run-1', notification_id: 'notice-1' } }, error: null })
      }),
      http.post(/\/api\/v1\/notifications\/notice-1\/read$/, ({ request }) => {
        calls.push({ method: request.method, path: new URL(request.url).pathname })
        return HttpResponse.json({ data: { notification_id: 'notice-1', changed: true }, error: null })
      }),
    )
    renderPage(true)
    await screen.findByText('贵州茅台')

    await user.click(screen.getByRole('button', { name: '生成深度研究简报' }))

    await waitFor(() => expect(success).toHaveBeenCalledWith('深度研究简报已成功生成'))
    expect(calls).toContainEqual({ method: 'POST', path: '/api/v1/notifications/notice-1/read' })
    expect(screen.queryByText('操作请求已完成；请查看结果状态。')).not.toBeInTheDocument()
    success.mockRestore()
  })

  it('reads a cached ranking on load and contacts AKShare only after refresh is clicked', async () => {
    const user = userEvent.setup()
    server.use(
      http.get(/\/api\/v1\/market-rankings$/, ({ request }) => {
        calls.push({ method: request.method, path: new URL(request.url).pathname })
        return HttpResponse.json({ data: { state: '数据缺失', source: 'AKShare', checked_at: null, error_code: null, items: { gainers: [], losers: [], volume: [], amount: [] } }, error: null })
      }),
      http.post(/\/api\/v1\/market-rankings\/refresh$/, ({ request }) => {
        calls.push({ method: request.method, path: new URL(request.url).pathname })
        return HttpResponse.json({ data: { operation: 'market_rankings_refresh', status: 'succeeded', error_code: null, details: { source: 'AKShare', item_count: 40 } }, error: null })
      }),
    )
    renderPage()

    expect(await screen.findByText('市场排行榜')).toBeVisible()
    expect(calls).toContainEqual({ method: 'GET', path: '/api/v1/market-rankings' })
    expect(calls).not.toContainEqual({ method: 'POST', path: '/api/v1/market-rankings/refresh' })

    await user.click(screen.getByRole('button', { name: '刷新排行榜' }))
    await waitFor(() => expect(calls).toContainEqual({ method: 'POST', path: '/api/v1/market-rankings/refresh' }))
  })

  it('uses short table headings and A-share red-green semantics for ranking change values', async () => {
    const user = userEvent.setup()
    const item = { rank: 1, ts_code: '600519.SH', name: '贵州茅台', latest_price: 1450, change_percent: 1.1, volume: 800, amount: 44_000_000, as_of: '2026-07-26T18:00:00' }
    server.use(http.get(/\/api\/v1\/market-rankings$/, () => HttpResponse.json({ data: { state: '可用', source: 'AKShare·腾讯', checked_at: '2026-07-26T18:00:00', error_code: null, items: { gainers: [item], losers: [{ ...item, change_percent: -1.1 }], volume: [item], amount: [item] } }, error: null })))
    renderPage()

    expect(await screen.findByRole('columnheader', { name: '涨幅' })).toBeVisible()
    expect(screen.getByText('1.10%').closest('td')).toHaveClass('market-rankings__metric--up')
    await user.click(screen.getByRole('tab', { name: '跌幅榜' }))
    expect(screen.getByRole('columnheader', { name: '跌幅' })).toBeVisible()
    expect(screen.getByText('-1.10%').closest('td')).toHaveClass('market-rankings__metric--down')
  })

  it('renders the cached industry between stock and latest price and calls it uncovered when absent', async () => {
    const user = userEvent.setup()
    const item = { rank: 1, ts_code: '600519.SH', name: '贵州茅台', industry_name: '白酒', industry_source: 'tushare-ranking-industry-600519.SH', industry_checked_at: '2026-07-26T18:00:00', latest_price: 1450, change_percent: 1.1, volume: 800, amount: 44_000_000, as_of: '2026-07-26T18:00:00' }
    const uncovered = { ...item, ts_code: '000001.SZ', name: '平安银行', industry_name: null, industry_source: null, industry_checked_at: null, change_percent: -1.1 }
    server.use(http.get(/\/api\/v1\/market-rankings$/, () => HttpResponse.json({ data: { state: '可用', source: 'AKShare·腾讯', checked_at: '2026-07-26T18:00:00', error_code: null, items: { gainers: [item], losers: [uncovered], volume: [item], amount: [item] } }, error: null })))
    renderPage()

    expect(await screen.findByRole('columnheader', { name: '行业' })).toBeVisible()
    expect(screen.getByText('白酒')).toBeVisible()
    await user.click(screen.getByRole('tab', { name: '跌幅榜' }))
    expect(screen.getByText('--')).toBeVisible()
  })
})
