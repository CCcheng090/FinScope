import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { dataAdapter, resetDataAdapter } from '../../app/dataBoundary'
import { AppShell } from './AppShell'

const notice = '开发数据：仅用于界面联调，不代表真实缓存、评分、风险或研究结论。'

function renderShell(adapter: { kind: 'api' | 'mock'; developmentDataNotice?: string }) {
  Object.assign(dataAdapter, { ...adapter, getNotifications: async () => ({ items: [] }) })
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<MemoryRouter><QueryClientProvider client={queryClient}><AppShell title="测试工作台"><p>内容</p></AppShell></QueryClientProvider></MemoryRouter>)
}

describe('AppShell development data notice', () => {
  afterEach(() => {
    cleanup()
    resetDataAdapter()
    Object.assign(dataAdapter, { developmentDataNotice: undefined })
  })

  it('shows the persistent development-data warning only when the adapter is in mock mode', () => {
    renderShell({ kind: 'mock', developmentDataNotice: notice })
    expect(screen.getByText(notice)).toBeVisible()
  })

  it('does not show a development-data warning in API mode', () => {
    renderShell({ kind: 'api' })
    expect(screen.queryByText(notice)).not.toBeInTheDocument()
  })
})
