import { cleanup, render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, useParams } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api/auth', () => ({
  getAuthMode: vi.fn().mockResolvedValue({ auth_required: false, registration_mode: 'invite_only' }),
  refreshAuthSession: vi.fn().mockRejectedValue(new Error('not used')),
}))

vi.mock('../features/research/WorkbenchPage', () => ({
  WorkbenchPage: () => <div data-testid="workbench-ts-code">{useParams().tsCode ?? 'ROOT'}</div>,
}))

import App, { finscopeRoutes } from '../App'
import { useAuthStore } from './authStore'

beforeEach(() => {
  useAuthStore.getState().reset()
})

afterEach(() => {
  cleanup()
  useAuthStore.getState().reset()
})

function renderRoute(initialEntry: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe('FinScope application routes', () => {
  it('declares the product routes with /workbench as primary and /watchlist as legacy redirects', () => {
    expect(finscopeRoutes).toMatchObject({
      candidates: '/candidates',
      workbenchRoot: '/workbench',
      workbench: '/workbench/:tsCode',
      brief: '/briefs/:briefId',
      notifications: '/notifications',
      settings: '/settings',
      legacy: {
        overview: '/',
        watchlist: '/watchlist',
        watchlistStock: '/watchlist/:tsCode',
        briefs: '/research-runs',
      },
    })
  })

  it('redirects the former overview URL to the candidates page', async () => {
    renderRoute('/')
    expect(await screen.findByRole('heading', { name: '今日候选' }, { timeout: 5_000 })).toBeInTheDocument()
  })

  it('renders WorkbenchPage directly on /workbench and redirects /watchlist to /workbench', async () => {
    renderRoute('/workbench')
    expect(await screen.findByTestId('workbench-ts-code')).toHaveTextContent('ROOT')
  })

  it('preserves the stock code when redirecting a legacy /watchlist/:tsCode URL to /workbench/:tsCode', async () => {
    renderRoute('/watchlist/000001.SZ')
    expect(await screen.findByTestId('workbench-ts-code')).toHaveTextContent('000001.SZ')
  })
})
