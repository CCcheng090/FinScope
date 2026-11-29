import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter } from 'react-router-dom'

import { AppShell } from './AppShell'
import { resetDataAdapter } from '../../app/dataBoundary'
import { useUiStore } from '../../app/uiStore'

const calls: Array<{ method: string; path: string }> = []
const server = setupServer(
  http.get(/\/api\/v1\/notifications$/, ({ request }) => {
    calls.push({ method: request.method, path: new URL(request.url).pathname })
    return HttpResponse.json({ data: { items: [{ notification_id: 'notice-1', ts_code: '600519.SH', category: 'research', title: '深度研究简报已成功生成', body: '贵州茅台的简报已归档。', created_at: '2026-07-26T18:00:00', read_at: null }] }, error: null })
  }),
  http.post(/\/api\/v1\/notifications\/read-all$/, ({ request }) => {
    calls.push({ method: request.method, path: new URL(request.url).pathname })
    return HttpResponse.json({ data: { changed_count: 1 }, error: null })
  }),
)

function renderShell() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<MemoryRouter><QueryClientProvider client={client}><AppShell title="测试工作区"><p>工作台内容</p></AppShell></QueryClientProvider></MemoryRouter>)
}

beforeEach(() => { calls.length = 0; useUiStore.getState().reset(); server.listen({ onUnhandledRequest: 'error' }) })
afterEach(() => { cleanup(); resetDataAdapter(); server.resetHandlers(); server.close() })

describe('AppShell notification popover', () => {
  it('opens cached notifications without navigating and supports marking all read', async () => {
    const user = userEvent.setup()
    renderShell()

    await waitFor(() => expect(calls).toContainEqual({ method: 'GET', path: '/api/v1/notifications' }))
    expect(screen.getAllByText('1').length).toBeGreaterThan(0)
    await user.click(screen.getByRole('button', { name: '打开通知' }))
    const popover = (await screen.findAllByLabelText('消息通知')).find(
      (element) => !element.closest('.ant-popover-hidden'),
    )
    expect(popover).toBeDefined()
    expect(within(popover as HTMLElement).getByText('深度研究简报已成功生成')).toBeInTheDocument()
    const markAllButton = within(popover as HTMLElement).getByRole('button', { name: '全部标为已读' })
    await waitFor(() => expect(markAllButton).toBeVisible())
    expect(calls).toContainEqual({ method: 'GET', path: '/api/v1/notifications' })
    expect(within(popover as HTMLElement).getByRole('link', { name: '查看全部通知' })).toHaveAttribute('href', '/notifications')

    await user.click(markAllButton)
    await waitFor(() => expect(calls).toContainEqual({ method: 'POST', path: '/api/v1/notifications/read-all' }))
    expect(screen.getByText('测试工作区')).toBeVisible()
  })
})
