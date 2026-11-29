import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { MemoryRouter } from 'react-router-dom'

import { NotificationCenterPage } from './NotificationCenterPage'
import { setDataAdapter, resetDataAdapter, type DataAdapter } from '../../app/dataBoundary'

const adapter: DataAdapter = {
  kind: 'api',
  getOverview: async () => { throw new Error('not used') },
  getStocks: async () => ({ items: [] }),
  getWorkbench: async () => { throw new Error('not used') },
  getDailyBars: async (_tsCode, range) => ({ ts_code: '000001.SZ', requested_range: range, state: '数据缺失', available_from: null, available_to: null, total_count: 0, bars: [] }),
  getResearchRuns: async () => ({ items: [] }),
  getResearchRun: async () => { throw new Error('not used') },
  deleteResearchRun: async () => { throw new Error('not used') },
  getHealth: async () => { throw new Error('not used') },
  getLatestScan: async () => ({ latest_scheduled_scan: null }),
  getNotifications: async () => ({ items: [{ notification_id: 'n-1', ts_code: '000001.SZ', category: 'risk', title: '重大公告核查', body: '来源暂未覆盖，不代表没有风险。', created_at: '2026-07-26T08:00:00', read_at: null }] }),
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<MemoryRouter><QueryClientProvider client={client}><NotificationCenterPage /></QueryClientProvider></MemoryRouter>)
}

afterEach(() => { cleanup(); resetDataAdapter() })

describe('NotificationCenterPage', () => {
  it('shows unread notification facts and filters stored in the UI state', async () => {
    setDataAdapter(adapter)
    renderPage()
    expect(await screen.findByText('重大公告核查')).toBeVisible()
    expect(screen.getByRole('radio', { name: '未读' })).toBeInTheDocument()
    expect(screen.getByText('来源暂未覆盖，不代表没有风险。')).toBeVisible()
  })
})
