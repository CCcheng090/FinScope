import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter } from 'react-router-dom'

import { useAuthStore } from '../../app/authStore'
import { OperationsPage } from './OperationsPage'

const calls: Array<{ method: string; path: string }> = []
const server = setupServer(
  http.get(/\/api\/v1\/operations\/health$/, ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { schema_ready: true, daily_bar_count: 12, latest_cache_at: null, latest_scheduled_scan: null, state: 'cache_ready', app_version: 'test' }, error: null }) }),
  http.get(/\/api\/v1\/operations\/scans\/latest$/, ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { latest_scheduled_scan: null }, error: null }) }),
  http.get(/\/api\/v1\/notifications$/, ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { items: [] }, error: null }) }),
  http.post(/\/api\/v1\/scans\/cache$/, ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { operation: 'cache_scan', status: 'succeeded', error_code: null, details: {} }, error: null }) }),
  http.post(/\/api\/v1\/notifications\/read-all$/, ({ request }) => { calls.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { changed_count: 0 }, error: null }) }),
)

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return { client, ...render(<MemoryRouter><QueryClientProvider client={client}><OperationsPage /></QueryClientProvider></MemoryRouter>) }
}

beforeEach(() => { calls.length = 0; useAuthStore.getState().reset(); server.listen({ onUnhandledRequest: 'error' }) })
afterEach(() => { cleanup(); useAuthStore.getState().reset(); server.resetHandlers(); server.close() })

describe('OperationsPage', () => {
  it('loads with GET requests only and retains the uncovered CSI 300 status', async () => {
    renderPage()
    expect(await screen.findByText('沪深 300 自动扫描：尚未接通')).toBeVisible()
    expect(calls.every((call) => call.method === 'GET')).toBe(true)
  })

  it('posts a manual cache scan only after its explicit button click', async () => {
    const user = userEvent.setup()
    renderPage()
    await screen.findByText('手动缓存扫描')
    expect(calls.some((call) => call.method === 'POST')).toBe(false)
    await user.click(screen.getByRole('button', { name: '手动运行缓存扫描' }))
    await waitFor(() => expect(calls).toContainEqual({ method: 'POST', path: '/api/v1/scans/cache' }))
    expect(await screen.findByRole('status')).toHaveTextContent('操作请求已完成')
  })

  it('invalidates all workbench projections only after a successful manual scan', async () => {
    const user = userEvent.setup()
    const { client } = renderPage()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    await screen.findByText('手动缓存扫描')
    expect(invalidate).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: '手动运行缓存扫描' }))
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ['workbench'] }))
  })

  it('marks notifications read without invalidating unrelated scan or health projections', async () => {
    const user = userEvent.setup()
    const { client } = renderPage()
    const invalidate = vi.spyOn(client, 'invalidateQueries')
    await screen.findByText('站内提醒')
    await user.click(screen.getByRole('button', { name: '全部标为已读' }))
    await waitFor(() => expect(invalidate).toHaveBeenCalledWith({ queryKey: ['notifications'] }))
    expect(invalidate).toHaveBeenCalledWith({ queryKey: ['overview'] })
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['health'] })
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['latest-scan'] })
    expect(invalidate).not.toHaveBeenCalledWith({ queryKey: ['workbench'] })
  })

  it('guards operations page for non-admin cloud users without issuing admin queries', async () => {
    useAuthStore.getState().setAuthMode(true, 'cloud', 5)
    useAuthStore.getState().setSession('user-jwt', {
      user_id: 'u-2', email: 'bob@example.com', display_name: 'Bob', role: 'user',
      brief_quota: { total: 5, used: 0, reserved: 0, remaining: 5, unlimited: false },
    })

    renderPage()
    expect(await screen.findByText('运维台账仅限管理员或本地工作台访问')).toBeVisible()
    expect(screen.queryByRole('button', { name: '手动运行缓存扫描' })).toBeNull()
    expect(calls.some((call) => call.path === '/api/v1/operations/health')).toBe(false)
  })
})
