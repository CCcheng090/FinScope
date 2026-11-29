import { render, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, useParams } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

vi.mock('../features/research/WorkbenchPage', () => ({
  WorkbenchPage: () => <div data-testid="workbench-ts-code">{useParams().tsCode}</div>,
}))

import App, { finscopeRoutes } from '../App'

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
  it('declares the five product routes and keeps legacy URLs as redirects', () => {
    expect(finscopeRoutes).toMatchObject({
      candidates: '/candidates',
      workbench: '/watchlist/:tsCode',
      brief: '/briefs/:briefId',
      notifications: '/notifications',
      settings: '/settings',
      legacy: {
        overview: '/',
        workbench: '/workbench/:tsCode',
        briefs: '/research-runs',
      },
    })
  })

  it('redirects the former overview URL to the candidates page', async () => {
    renderRoute('/')
    expect(await screen.findByRole('heading', { name: '今日候选' })).toBeInTheDocument()
  })

  it('preserves the stock code when redirecting a former workbench URL', async () => {
    renderRoute('/workbench/000001.SZ')
    expect(await screen.findByTestId('workbench-ts-code')).toHaveTextContent('000001.SZ')
  })
})
