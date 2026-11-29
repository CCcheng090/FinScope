import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { MemoryRouter } from 'react-router-dom'

import { SettingsPage } from './SettingsPage'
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
  getNotifications: async () => ({ items: [] }),
  getHealth: async () => ({ schema_ready: true, daily_bar_count: 42, latest_cache_at: '2026-07-25T18:00:00', latest_scheduled_scan: null, state: 'cache_ready', app_version: 'test' }),
  getLatestScan: async () => ({ latest_scheduled_scan: null }),
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<MemoryRouter><QueryClientProvider client={client}><SettingsPage /></QueryClientProvider></MemoryRouter>)
}

afterEach(() => { cleanup(); resetDataAdapter() })

describe('SettingsPage', () => {
  it('reports cache health and explicitly qualifies CSI 300 as not connected', async () => {
    setDataAdapter(adapter)
    renderPage()
    expect(await screen.findByText('沪深 300 自动扫描：尚未接通')).toBeVisible()
    expect(screen.getByText('42')).toBeVisible()
    expect(screen.getByText('SQLite 缓存')).toBeVisible()
  })
})
