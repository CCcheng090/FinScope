import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import { ArchivePage } from './ArchivePage'
import { resetDataAdapter, setDataAdapter, type DataAdapter } from '../../app/dataBoundary'
import type { ResearchRunDetail } from '../../types/api'

const run: ResearchRunDetail = {
  run_id: 'run-brief-1', ts_code: '600519.SH', name: '贵州茅台', scorecard_id: 'scorecard-1', model_name: 'deepseek-v4-pro', prompt_version: 'research-v1', created_at: '2026-07-26T18:00:00', snapshot_state: 'legacy_missing',
  brief: { final_summary: '冻结研究结论', risk_level: 'medium', evidence_completeness: 0.8, action: 'review', generated_at: '2026-07-26T18:00:00', disclaimer: '本简报仅供研究参考，不构成任何投资建议或交易指引。', event: {}, assessments: [] },
  snapshot: null,
}

let archiveDeleted = false
const adapter: DataAdapter = {
  kind: 'api', getOverview: async () => { throw new Error('not used') }, getStocks: async () => ({ items: [] }), getWorkbench: async () => { throw new Error('not used') }, getDailyBars: async (_code, range) => ({ ts_code: '600519.SH', requested_range: range, state: '数据缺失', available_from: null, available_to: null, total_count: 0, bars: [] }), getResearchRuns: async () => ({ items: archiveDeleted ? [] : [{ run_id: 'run-brief-1', ts_code: '600519.SH', name: '贵州茅台', model_name: 'deepseek-v4-pro', prompt_version: 'research-v1', created_at: '2026-07-26T18:00:00', snapshot_state: 'legacy_missing' }] }), getResearchRun: async () => run, deleteResearchRun: async () => { archiveDeleted = true; return { run_id: 'run-brief-1', deleted: true } }, getNotifications: async () => ({ items: [] }), getHealth: async () => { throw new Error('not used') }, getLatestScan: async () => ({ latest_scheduled_scan: null }),
}

const calls: string[] = []
const server = setupServer(http.post(/\/api\/v1\/research-runs\/run-brief-1\/notification\/read$/, ({ request }) => {
  calls.push(new URL(request.url).pathname)
  return HttpResponse.json({ data: { notification_id: 'notice-brief-1', changed: true }, error: null })
}))

beforeEach(() => { calls.length = 0; archiveDeleted = false; setDataAdapter(adapter); server.listen({ onUnhandledRequest: 'error' }) })
afterEach(() => { cleanup(); resetDataAdapter(); server.resetHandlers(); server.close() })

describe('ArchivePage', () => {
  it('marks notification read, removes Markdown and PDF exports, and defaults to concise HTML options', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<MemoryRouter initialEntries={['/briefs/run-brief-1']}><QueryClientProvider client={client}><Routes><Route path="/briefs/:briefId" element={<ArchivePage />} /></Routes></QueryClientProvider></MemoryRouter>)

    expect((await screen.findAllByText('冻结研究结论')).length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: /导出 Markdown/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /PDF/ })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: /导出 HTML 研报/ })).toBeVisible()
    expect(screen.getByRole('button', { name: /研报预览/ })).toBeVisible()
    expect(screen.getByRole('checkbox', { name: '附带辩论过程' })).not.toBeChecked()
    expect(screen.getByRole('checkbox', { name: '附带溯源证据' })).not.toBeChecked()
    await waitFor(() => expect(calls).toEqual(['/api/v1/research-runs/run-brief-1/notification/read']))
  })

  it('opens an isolated interactive HTML preview modal and updates preview live when toggling optional appendices', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<MemoryRouter initialEntries={['/briefs/run-brief-1']}><QueryClientProvider client={client}><Routes><Route path="/briefs/:briefId" element={<ArchivePage />} /></Routes></QueryClientProvider></MemoryRouter>)

    expect((await screen.findAllByText('冻结研究结论')).length).toBeGreaterThan(0)
    fireEvent.click(screen.getByRole('button', { name: /研报预览/ }))

    const iframe = await screen.findByTitle('贵州茅台 研究简报预览')
    expect(iframe).toBeInTheDocument()
    expect(screen.getByText('精简阅读版')).toBeInTheDocument()
    // Isolated opaque origin: scripts allowed for report interaction, never allow-same-origin
    expect(iframe.getAttribute('sandbox')).toContain('allow-scripts')
    expect(iframe.getAttribute('sandbox')).not.toContain('allow-same-origin')
    expect(iframe.getAttribute('srcdoc')).toContain('冻结研究结论')
    expect(iframe.getAttribute('srcdoc')).not.toContain('data-tab-panel="debate"')
    expect(iframe.getAttribute('srcdoc')).not.toContain('data-tab-panel="sources"')

    fireEvent.click(screen.getByRole('checkbox', { name: '附带多空辩论与分析师过程' }))
    fireEvent.click(screen.getByRole('checkbox', { name: '附带可溯源证据附录' }))

    expect(screen.getByText('完整版（含辩论与溯源）')).toBeInTheDocument()
    expect(iframe.getAttribute('srcdoc')).toContain('data-tab-panel="debate"')
    expect(iframe.getAttribute('srcdoc')).toContain('data-tab-panel="sources"')
  })

  it('uses Chinese archive labels, shows name with code, and deletes only after confirmation', async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(<MemoryRouter initialEntries={['/briefs']}><QueryClientProvider client={client}><Routes><Route path="/briefs" element={<ArchivePage />} /></Routes></QueryClientProvider></MemoryRouter>)

    expect(await screen.findByText('贵州茅台')).toBeVisible()
    expect(screen.getByText('600519.SH')).toBeVisible()
    expect(screen.getByText('旧简报缺少归档资料')).toBeVisible()
    expect(screen.getByRole('button', { name: '查看研究简报' })).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: '删除简报' }))
    expect((await screen.findAllByText('删除后无法恢复，仅删除这条历史研究简报。')).some((element) => element.closest('.ant-popover-hidden') === null)).toBe(true)
    fireEvent.click(await screen.findByRole('button', { name: '确认删除简报' }))
    await waitFor(() => expect(screen.queryByText('贵州茅台')).not.toBeInTheDocument())
  })
})
