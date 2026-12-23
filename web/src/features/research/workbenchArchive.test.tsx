import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import { useAuthStore } from '../../app/authStore'
import { ArchivePage } from './ArchivePage'
import { safeReportFilename } from './briefReportModel'
import { renderResearchHtmlDocument } from './htmlReport'
import { WorkbenchPage } from './WorkbenchPage'

const requests: Array<{ method: string; path: string }> = []

const workbenchPayload = {
  data: {
    identity: { ts_code: '600519.SH', name: '贵州茅台', enabled: true },
    market: { state: 'available', latest_data_at: '2026-07-25T15:00:00', bars: [
      { traded_at: '2026-07-24T15:00:00', open: 1400, high: 1420, low: 1390, close: 1410, volume: 125000, ma5: 1401, ma20: 1388, ma60: 1320, source_id: 'market-1' },
      { traded_at: '2026-07-25T15:00:00', open: 1410, high: 1430, low: 1402, close: 1425, volume: 132000, ma5: 1409, ma20: 1391, ma60: 1324, source_id: 'market-1' },
    ] },
    scorecard: { state: 'available', data: { score: 66, rating: '看多', coverage_rate: 0.7, style: 'balanced', policy_version: 'attention-v3', base_score: 71, risk_penalty: 5, hard_risk_triggered: false, data_gaps: ['估值来源不可用'], risk_not_covered: ['质押'], factor_scores: { technical: 80, fundamental: 60 }, factor_details: { technical: { osc_bull: 4, osc_neutral: 6, osc_bear: 1, osc_total: 11, osc_rating: '看多', ma_bull: 13, ma_neutral: 1, ma_bear: 1, ma_total: 15, ma_rating: '强烈看多', tv_bull: 17, tv_neutral: 7, tv_bear: 2, tv_total: 26, tv_rating: '强烈看多' } } }, gaps: ['industry/AKShare/stock_individual_info_em：unavailable', '估值来源不可用'] },
    risk: { state: '已核查', qualified_status: '未发现已验证硬风险熔断，不代表全部风险已核查。', snapshot: { state: 'available', data: {} }, verified_penalties: { state: '未覆盖', items: [] }, gaps: ['质押未覆盖'] },
    financial: { state: 'available', data: { revenue_yoy: 0.1, roe: 0.2 } },
    industry: { state: 'available', data: { industry_name: '白酒', industry_kind: 'non_financial' } },
    valuation: { state: 'available', data: {
      as_of: '2026-07-24T00:00:00',
      industry_name: '白酒',
      pe_ttm: 24.6,
      pb: 8.2,
      industry_pe_percentile: 0.23,
      industry_pb_percentile: 0.74,
      pe_peer_count: 51,
      pb_peer_count: 57,
      valuation_method: 'sina_hq_node_exact_industry',
      valuation_method_version: 'v1',
      peer_evidence_source_id: 'peer-valuation-1',
      source_verified: true,
    } },
    verified_events: { state: 'available', items: [{ title: '已验证公告', summary: '公告摘要', occurred_at: '2026-07-24T09:00:00', source_id: 'notice-1' }] },
    source_statuses: { state: 'available', items: [
      { ts_code: '600519.SH', domain: 'market', availability: 'available', checked_at: '2026-07-25T15:10:00', as_of: '2026-07-25T15:00:00', source_ids: ['market-1'], error_code: null },
      { ts_code: '600519.SH', domain: 'news', availability: 'unavailable', checked_at: '2026-07-25T15:10:00', as_of: null, source_ids: [], error_code: 'source_unavailable' },
    ] },
    sources: { state: 'available', items: [{ source_id: 'market-1', source_type: 'market', title: '冻结行情', published_at: '2026-07-25T15:00:00', excerpt: '缓存日线' }] },
    provenance: { state: 'partial', missing_source_ids: ['notice-1'] },
    trading_profile: {
      bar_count: 120,
      latest_close: 1425,
      avg_amount_20d_yuan: 4_850_000_000,
      low_liquidity_2e: false,
      chg_5d_pct: 3.42,
      zone_window_bars: 120,
      zone_120d: 0.62,
      chase_high_warning: false,
      risk_window_bars: 120,
      ann_vol_pct: 21.4,
      max_drawdown_pct: -12.8,
      worst_5d_pct: -5.6,
      worst_20d_pct: -9.4,
      next_limit_up: 1567.5,
      next_limit_down: 1282.5,
      limit_ratio: 0.1,
    },
    recent_briefs: [{
      run_id: 'run-1',
      model_name: 'deepseek-v4-pro',
      prompt_version: 'debate-v3-r2@institutional_balanced@1.1.0',
      created_at: '2026-07-25T18:00:00',
      snapshot_state: 'valid',
      risk_level: 'medium',
      final_summary: '多空辩论后偏向关注，核心观察业绩兑现与渠道动销。',
      verdict_winner: 'bull',
      verdict_conviction: 'medium',
      debate_rounds_completed: 2,
    }],
  }, error: null,
}

const runListPayload = { data: { items: [{ run_id: 'run-1', ts_code: '600519.SH', name: '贵州茅台', model_name: 'deepseek-v4-pro', prompt_version: 'research-v3', created_at: '2026-07-25T18:00:00', snapshot_state: 'valid' }] }, error: null }
const runDetailPayload = { data: {
  ...runListPayload.data.items[0], scorecard_id: 'score-1',
  brief: { final_summary: '冻结的研究结论', risk_level: 'medium', evidence_completeness: 0.8, action: 'review', generated_at: '2026-07-25T18:00:00', disclaimer: '仅供研究辅助', event: { title: '事件标题' }, assessments: [
    { agent_name: 'manager', stance: 'audit', summary: '待验证估值来源', claims: ['存在研究分歧'], evidence_ids: ['market-1'], uncertainties: ['估值数据缺失'], confidence: 0.7 },
    { agent_name: 'bull', stance: 'positive', summary: '正向依据', claims: ['技术形态改善'], evidence_ids: ['market-1'], uncertainties: [], confidence: 0.6 },
    { agent_name: 'bear', stance: 'caution', summary: '风险反例', claims: ['估值无法验证'], evidence_ids: ['market-1'], uncertainties: ['估值数据缺失'], confidence: 0.7 },
    { agent_name: 'technical_analyst', stance: 'fact', summary: '技术可验证结论', claims: ['MA5 高于 MA20'], evidence_ids: ['market-1'], uncertainties: [], confidence: 0.9 },
    { agent_name: 'fundamental_analyst', stance: 'fact', summary: '基本面可验证结论', claims: ['营收增长'], evidence_ids: ['market-1'], uncertainties: [], confidence: 0.9 },
    { agent_name: 'news_event_analyst', stance: 'fact', summary: '新闻可验证结论', claims: ['公告事件'], evidence_ids: ['market-1'], uncertainties: [], confidence: 0.9 },
  ] },
  snapshot: { version: '1', scorecard_id: 'score-1', scorecard: { score: 61, rating: '适度关注', coverage_rate: 0.7 }, sources: { 'market-1': { source_id: 'market-1', source_type: 'market', title: '冻结行情', published_at: '2026-07-25T15:00:00', excerpt: '缓存日线' } }, resolved_source_ids: ['market-1'], unresolved_source_ids: ['notice-1'], data_gaps: ['估值来源不可用'] },
}, error: null }

const server = setupServer(
  http.get(/\/api\/v1\/notifications$/, () => HttpResponse.json({ data: { items: [] }, error: null })),
  http.get(/\/api\/v1\/research-runs\/jobs$/, () => HttpResponse.json({ data: { items: [] }, error: null })),
  http.post(/\/api\/v1\/research-runs\/[^/]+\/notification\/read$/, () => HttpResponse.json({ data: { notification_id: 'notice-1', changed: false }, error: null })),
  http.get(/\/api\/v1\/stocks\/600519\.SH\/workbench$/, ({ request }) => { requests.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json(workbenchPayload) }),
  http.get(/\/api\/v1\/stocks\/600519\.SH\/daily-bars$/, ({ request }) => { requests.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { ts_code: '600519.SH', requested_range: '3m', state: 'available', available_from: '2026-07-24T15:00:00', available_to: '2026-07-25T15:00:00', total_count: 2, bars: workbenchPayload.data.market.bars }, error: null }) }),
  http.get(/\/api\/v1\/research-runs$/, ({ request }) => { requests.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json(runListPayload) }),
  http.get(/\/api\/v1\/research-runs\/run-1$/, ({ request }) => { requests.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json(runDetailPayload) }),
  http.get(/\/api\/v1\/research-runs\/run-2$/, ({ request }) => { requests.push({ method: request.method, path: new URL(request.url).pathname }); return HttpResponse.json({ data: { ...runDetailPayload.data, run_id: 'run-2', brief: { ...runDetailPayload.data.brief, final_summary: '第二条冻结结论' } }, error: null }) }),
)

function renderWithQuery(ui: React.ReactNode, route = '/') {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<MemoryRouter initialEntries={[route]}><QueryClientProvider client={client}><Routes><Route path="/workbench/:tsCode" element={ui} /><Route path="/briefs/:briefId" element={ui} /><Route path="*" element={ui} /></Routes></QueryClientProvider></MemoryRouter>)
}

beforeEach(() => { requests.length = 0; useAuthStore.getState().reset(); server.listen({ onUnhandledRequest: 'error' }) })
afterEach(() => { cleanup(); useAuthStore.getState().reset(); server.resetHandlers(); server.close() })

describe('WorkbenchPage', () => {
  it('keeps two clean primary actions in the workbench toolbar and demotes single-stock refresh to a subtle icon', async () => {
    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')

    await screen.findByText('贵州茅台')

    expect(screen.queryByText('自选股 / 600519.SH')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '强制刷新数据' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: '刷新单股缓存' })).toBeVisible()
    expect(screen.getByRole('button', { name: '生成深度研究简报' })).toBeVisible()
    expect(requests).toEqual([
      { method: 'GET', path: '/api/v1/stocks/600519.SH/workbench' },
      { method: 'GET', path: '/api/v1/stocks/600519.SH/daily-bars' },
    ])
  })

  it('renders compact risk sentinel inline and moves detailed gaps and provenance into the audit drawer', async () => {
    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    expect(await screen.findByText('贵州茅台')).toBeVisible()
    expect(screen.getAllByText('未发现已验证硬风险熔断，不代表全部风险已核查。')).not.toHaveLength(0)
    expect(screen.queryByText('风险雷达')).not.toBeInTheDocument()
    expect(screen.queryByText('数据状态与来源审计')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /来源审计/ }))
    expect(await screen.findByText('证据来源与引用关系')).toBeVisible()
    const auditSection = await screen.findByRole('region', { name: '风控与数据来源审计' })
    expect(within(auditSection).getByText('质押未覆盖')).toBeVisible()
    expect(within(auditSection).getByText('估值来源不可用')).toBeVisible()
    expect(within(auditSection).getByText('行业分类：来源暂不可用')).toBeVisible()
    expect(screen.getByText(/来源快照不完整：notice-1/)).toBeVisible()
  })

  it('renders deterministic trading boundaries, historical drawdowns, and archived briefs for the current stock', async () => {
    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    await screen.findByText('贵州茅台')

    expect(screen.getByText('交易边界与历史风控')).toBeVisible()
    expect(screen.getByText('62% · 中枢区间')).toBeVisible()
    expect(screen.getByText('48.50亿')).toBeVisible()
    expect(screen.getByText('1567.50')).toBeVisible()
    expect(screen.getByText('1282.50')).toBeVisible()
    expect(screen.getByText('21.4%')).toBeVisible()
    expect(screen.getByText('-12.8%')).toBeVisible()

    expect(screen.getByText('历史研究简报')).toBeVisible()
    expect(screen.getByText('多头占优')).toBeVisible()
    expect(screen.getByText(/多空辩论后偏向关注/)).toBeVisible()
  })

  it('renders the 5-tier A-share rating gauge and compact technical vote summary without a 26-row table', async () => {
    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')

    await screen.findByText('贵州茅台')

    expect(screen.getByLabelText('关注等级仪表盘')).toBeVisible()
    expect(screen.getByLabelText('强烈看空，0–24 分')).toBeVisible()
    expect(screen.getByLabelText('看多，55–74 分')).toBeVisible()
    expect(screen.getByLabelText('强烈看多，75–100 分')).toBeVisible()
    const needle = document.querySelector('.attention-rating-gauge__needle')
    expect(needle).not.toBeNull()
    expect(needle?.getAttribute('transform')).toBeNull()
    expect((needle as SVGGElement).style.transform).toBe('rotate(36deg)')
    const pivot = document.querySelector('.attention-rating-gauge__pivot-outer')
    expect(pivot?.getAttribute('cx')).toBe('100')
    expect(pivot?.getAttribute('cy')).toBe('90')
    expect(screen.getByLabelText('技术指标投票汇总')).toBeVisible()
    expect(screen.getByText('震荡指标')).toBeVisible()
    expect(screen.getByText('移动平均线')).toBeVisible()
    expect(screen.getByText('技术汇总')).toBeVisible()
    expect(screen.queryByText('/ 100')).not.toBeInTheDocument()
  })

  it('renders auditable peer valuation comparisons from the cached backend fields', async () => {
    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')

    await screen.findByText('贵州茅台')

    expect(screen.getByText('同行估值分位')).toBeVisible()
    expect(screen.getByText('行业：白酒')).toBeVisible()
    expect(screen.getByText('行业分位 23%')).toBeVisible()
    expect(screen.getByText('行业分位 74%')).toBeVisible()
    expect(screen.getByText('PE 有效样本 51 家')).toBeVisible()
    expect(screen.getByText('PB 有效样本 57 家')).toBeVisible()
    expect(screen.getByRole('button', { name: '查看估值证据' })).toBeVisible()
    expect(screen.queryByText('同业比较未覆盖')).not.toBeInTheDocument()
  })

  it('places the rating gauge before the score-mode detail block', async () => {
    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')

    await screen.findByText('贵州茅台')

    const gauge = screen.getByLabelText('关注等级仪表盘')
    const scoreMode = screen.getByText('评分模式')
    expect(gauge.compareDocumentPosition(scoreMode) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('renders source availability summary in the header audit pill and mounts Lightweight Charts from the cached DTO', async () => {
    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    await screen.findByText('贵州茅台')
    expect(screen.getByRole('button', { name: /来源审计 · 1 项来源可用，1 项来源暂不可用/ })).toBeVisible()
    expect(screen.queryByText('news · unavailable')).not.toBeInTheDocument()
    expect(screen.queryByText('错误代码：source_unavailable')).not.toBeInTheDocument()
    expect(await screen.findByTestId('stock-kline-chart')).toBeVisible()
    expect(screen.getByLabelText('专业 K 线图')).toBeVisible()
    expect(screen.getByText('最新收盘（含涨跌）')).toBeVisible()
    expect(screen.getAllByText('+1.06%')).toHaveLength(2)
    expect(screen.queryByText('最新收盘')).not.toBeInTheDocument()
    expect(screen.queryByText('MA5')).not.toBeInTheDocument()
    expect(screen.queryByText('MA20')).not.toBeInTheDocument()
    expect(screen.queryByText('MA60')).not.toBeInTheDocument()
    expect(screen.queryByText('均线解读（缓存指标）')).not.toBeInTheDocument()
    expect(screen.getByText('昨收')).toBeVisible()
    expect(screen.getByText('涨跌额')).toBeVisible()
    expect(screen.getByText('振幅')).toBeVisible()
    expect(screen.getByText('量比')).toBeVisible()
    expect(screen.getByText('开盘')).toBeVisible()
    expect(screen.getAllByText('成交量').length).toBeGreaterThan(0)
    expect(screen.getByRole('radiogroup', { name: 'K线周期' })).toBeVisible()
    expect(screen.queryByRole('radiogroup', { name: '日线范围' })).not.toBeInTheDocument()
    expect(screen.getByText('BOLL')).toBeVisible()
    expect(screen.getByText('MACD')).toBeVisible()
    expect(screen.getByText('KDJ')).toBeVisible()
    expect(screen.getByRole('button', { name: '指标设置' })).toBeVisible()
    expect(screen.getByText('技术面')).toBeVisible()
    expect(screen.queryByText('industry/AKShare/stock_individual_info_em：unavailable')).not.toBeInTheDocument()
  })

  it('uses GET only while loading the cached workbench', async () => {
    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    await screen.findByText('贵州茅台')
    expect(requests).toEqual([
      { method: 'GET', path: '/api/v1/stocks/600519.SH/workbench' },
      { method: 'GET', path: '/api/v1/stocks/600519.SH/daily-bars' },
    ])
  })

  it('keeps source IDs in the audit drawer instead of showing them in the event timeline', async () => {
    server.use(http.get(/\/api\/v1\/stocks\/600519\.SH\/workbench$/, () => HttpResponse.json({
      data: {
        ...workbenchPayload.data,
        sources: {
          state: 'available',
          items: [
            ...workbenchPayload.data.sources.items,
            {
              source_id: 'notice-1', source_type: 'announcement', title: '已验证公告来源',
              published_at: '2026-07-24T09:00:00', excerpt: '公告摘要',
              url: 'https://static.cninfo.com.cn/finalpage/notice.PDF',
            },
          ],
        },
      },
      error: null,
    })))

    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')

    expect(await screen.findByRole('link', { name: '查看原文' })).toHaveAttribute(
      'href', 'https://static.cninfo.com.cn/finalpage/notice.PDF',
    )
    expect(screen.queryByText(/source_id:/)).not.toBeInTheDocument()
  })

  it('focuses the chart on daily K-line without an intraday tab and triggers refresh only when the subtle icon is clicked', async () => {
    server.use(http.post(/\/api\/v1\/stocks\/600519\.SH\/refresh$/, ({ request }) => {
      requests.push({ method: request.method, path: new URL(request.url).pathname })
      return HttpResponse.json({ data: { operation: 'refresh', status: 'succeeded', error_code: null, details: {} }, error: null })
    }))
    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    await screen.findByText('贵州茅台')
    await screen.findByTestId('stock-kline-chart')

    expect(screen.queryByRole('radio', { name: '分时' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '刷新分时数据' })).not.toBeInTheDocument()
    expect(requests.every((item) => item.method === 'GET')).toBe(true)

    fireEvent.click(screen.getByRole('button', { name: '刷新单股缓存' }))

    expect(await screen.findByText('单股缓存已刷新，正在读取最新本地数据。')).toBeVisible()
    expect(requests.some((item) => item.method === 'POST' && item.path === '/api/v1/stocks/600519.SH/refresh')).toBe(true)
  })

  it('rejects malformed nested workbench data instead of rendering it', async () => {
    server.use(http.get(/\/api\/v1\/stocks\/600519\.SH\/workbench$/, () => HttpResponse.json({ data: { ...workbenchPayload.data, source_statuses: { state: 'available', items: [{ domain: 'market', availability: 42 }] } }, error: null })))
    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    expect(await screen.findByText('工作台暂时无法加载')).toBeVisible()
  })

  it('shows granular Chinese toast notification on research failure over SSE without polling or rendering an inline banner', async () => {
    let pollCalls = 0
    const failedJob = {
      job_id: 'job-balance-402',
      ts_code: '600519.SH',
      name: '贵州茅台',
      status: 'failed',
      stage: 'failed',
      run_id: null,
      notification_id: 'notice-balance-402',
      error_code: 'llm_insufficient_balance',
      created_at: '2026-12-16T12:40:00',
      started_at: '2026-12-16T12:40:00',
      completed_at: '2026-12-16T12:40:05',
      updated_at: '2026-12-16T12:40:05',
    }
    const encoder = new TextEncoder()
    server.use(
      http.post(/\/api\/v1\/stocks\/600519\.SH\/research-runs$/, () => HttpResponse.json({
        data: { operation: 'research', status: 'queued', error_code: null, details: { job_id: 'job-balance-402', ts_code: '600519.SH', name: '贵州茅台' } },
        error: null,
      })),
      http.get(/\/api\/v1\/research-runs\/jobs\/job-balance-402\/stream$/, () => {
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(encoder.encode(`event: job\ndata: ${JSON.stringify(failedJob)}\n\n`))
            controller.close()
          },
        })
        return new HttpResponse(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream; charset=utf-8' },
        })
      }),
      http.get(/\/api\/v1\/research-runs\/jobs\/job-balance-402$/, () => {
        pollCalls += 1
        return HttpResponse.json({ data: failedJob, error: null })
      }),
    )

    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    await screen.findByText('贵州茅台')

    fireEvent.click(screen.getByRole('button', { name: '生成深度研究简报' }))
    const confirmBtn = await screen.findByRole('button', { name: /确\s*认\s*生\s*成/ })
    fireEvent.click(confirmBtn)

    expect(await screen.findByText('贵州茅台 · 模型账号余额不足')).toBeVisible()
    expect(screen.getByText(/HTTP 402/)).toBeVisible()
    expect(screen.getByRole('button', { name: '前往系统设置' })).toBeVisible()
    expect(pollCalls).toBe(0)
    expect(document.querySelector('.ant-notification-notice')).not.toBeNull()
    expect(document.querySelector('.workbench-job-banner')).toBeNull()
    expect(document.querySelector('.ant-alert-warning')).toBeNull()
    expect(screen.queryByText(/简报未完成/)).not.toBeInTheDocument()
  })

  it('recovers an in-flight research job on workbench reload over SSE without re-sending POST', async () => {
    let postCalls = 0
    const runningJob = {
      job_id: 'job-reload-1',
      ts_code: '600519.SH',
      name: '贵州茅台',
      status: 'running',
      stage: 'running',
      run_id: null,
      notification_id: null,
      error_code: null,
      created_at: new Date().toISOString(),
      started_at: new Date().toISOString(),
      completed_at: null,
      updated_at: new Date().toISOString(),
    }
    const encoder = new TextEncoder()
    server.use(
      http.post(/\/api\/v1\/stocks\/600519\.SH\/research-runs$/, () => {
        postCalls += 1
        return HttpResponse.json({ data: { operation: 'research', status: 'queued', error_code: null, details: {} }, error: null })
      }),
      http.get(/\/api\/v1\/research-runs\/jobs$/, () =>
        HttpResponse.json({ data: { items: [runningJob] }, error: null }),
      ),
      http.get(/\/api\/v1\/research-runs\/jobs\/job-reload-1\/stream$/, ({ request }) => {
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(encoder.encode(`event: job\ndata: ${JSON.stringify(runningJob)}\n\n`))
            request.signal.addEventListener('abort', () => {
              try {
                controller.close()
              } catch {
                // ignore
              }
            })
          },
        })
        return new HttpResponse(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream; charset=utf-8' },
        })
      }),
    )

    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    await screen.findByText('贵州茅台')

    expect(await screen.findByRole('status', { name: '研究简报实时生成进度' })).toBeVisible()
    expect(screen.getByText('多智能体协作分析与简报生成中')).toBeVisible()
    expect(screen.getByText(/已用 \d+ 秒/)).toBeVisible()
    expect(screen.getByText('实时推送')).toBeVisible()
    expect(postCalls).toBe(0)
  })
})

describe('ArchivePage', () => {
  it('opens a requested frozen brief directly and exposes its frozen source audit in a drawer', async () => {
    renderWithQuery(<ArchivePage />, '/briefs/run-1')

    expect(await screen.findByText('冻结的研究结论')).toBeVisible()
    expect(screen.getByText('生成时量化评分快照')).toBeVisible()
    expect(screen.queryByText('冻结行情')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: '查看证据来源与引用关系' }))
    const evidenceDrawer = await screen.findByRole('dialog', { name: '证据来源与引用关系' })
    expect(evidenceDrawer).toBeVisible()
    expect(within(evidenceDrawer).getByText('冻结行情')).toBeVisible()
    expect(screen.getByText('来源快照不完整：notice-1。缺失不代表来源不存在或风险不存在。')).toBeVisible()
    expect(requests).toEqual([{ method: 'GET', path: '/api/v1/research-runs/run-1' }])
  })

  it('labels an old archive without a frozen snapshot as audit unavailable instead of backfilling today data', async () => {
    server.use(http.get(/\/api\/v1\/research-runs\/run-1$/, () => HttpResponse.json({ data: { ...runDetailPayload.data, snapshot: null }, error: null })))
    renderWithQuery(<ArchivePage />, '/briefs/run-1')

    expect((await screen.findAllByText('冻结的研究结论')).length).toBeGreaterThan(0)
    expect(screen.getByText('归档资料不可用：旧简报未保存评分或证据资料；系统不会用今天的数据回填。')).toBeVisible()
  })

  it('shows reader-first summary by default and reveals full debate and analyst tabs on demand', async () => {
    renderWithQuery(<ArchivePage />)
    expect(await screen.findByText('deepseek-v4-pro')).toBeVisible()
    fireEvent.click(screen.getByRole('button', { name: '查看研究简报' }))
    expect((await screen.findAllByText('冻结的研究结论')).length).toBeGreaterThan(0)
    expect(screen.getByText('保存的证据资料不完整：notice-1')).toBeVisible()
    fireEvent.click(screen.getByRole('tab', { name: '多空对抗与分析师' }))
    expect(await screen.findByText('待验证估值来源')).toBeVisible()
    expect(screen.getByText('正向依据')).toBeVisible()
    expect(screen.getByText('风险反例')).toBeVisible()
    expect(screen.getByText('基本面可验证结论')).toBeVisible()
    expect(screen.getByText('新闻可验证结论')).toBeVisible()
    expect(requests).toEqual([
      { method: 'GET', path: '/api/v1/research-runs' },
      { method: 'GET', path: '/api/v1/research-runs/run-1' },
    ])
  })

  it('exports frozen HTML report facts without prompt or thought-chain fields', () => {
    const html = renderResearchHtmlDocument(runDetailPayload.data, { includeDebate: true, includeSources: true })
    expect(html).toContain('冻结的研究结论')
    expect(html).toContain('冻结行情')
    expect(html).not.toContain('research-v3')
    expect(html).not.toContain('prompt')
    expect(html).not.toContain('thought')
    expect(html).not.toContain('chain')
    expect(html).not.toContain('[object Object]')
  })

  it('escapes hostile frozen fields and creates a path-safe HTML report filename', () => {
    const hostile = { ...runDetailPayload.data, ts_code: '../../<script>alert(1)</script>', run_id: '..\\evil', model_name: '<img src=x onerror=alert(1)>', brief: { ...runDetailPayload.data.brief, final_summary: 'safe\n<script>injected</script>', assessments: [{ ...runDetailPayload.data.brief.assessments[0], claims: ['<a href="javascript:alert(1)">click</a>'] }] } }
    const html = renderResearchHtmlDocument(hostile, { includeDebate: true, includeSources: true })
    expect(html).not.toContain('<script>alert(1)</script>')
    expect(html).not.toContain('<script>injected</script>')
    expect(html).not.toContain('<img src=x onerror=alert(1)>')
    expect(html).not.toContain('<a href="javascript:alert(1)">click</a>')
    expect(safeReportFilename(hostile)).toMatch(/^finscope-[A-Za-z0-9._-]+\.html$/)
    expect(safeReportFilename(hostile)).not.toContain('..')
  })

  it('rejects malformed frozen detail DTO instead of rendering an archive', async () => {
    server.use(http.get(/\/api\/v1\/research-runs\/run-1$/, () => HttpResponse.json({ data: { ...runDetailPayload.data, brief: { ...runDetailPayload.data.brief, assessments: 'bad' } }, error: null })))
    renderWithQuery(<ArchivePage />)
    await screen.findByText('deepseek-v4-pro')
    fireEvent.click(screen.getByRole('button', { name: '查看研究简报' }))
    expect(await screen.findByText('研究简报暂时无法打开')).toBeVisible()
  })

  it('loads the frozen detail that the user selected, rather than always opening the newest row', async () => {
    server.use(http.get(/\/api\/v1\/research-runs$/, () => HttpResponse.json({ data: { items: [...runListPayload.data.items, { ...runListPayload.data.items[0], run_id: 'run-2', model_name: 'archive-model' }] }, error: null })))
    renderWithQuery(<ArchivePage />)
    await screen.findByText('archive-model')
    fireEvent.click(screen.getAllByRole('button', { name: '查看研究简报' })[1])
    expect((await screen.findAllByText('第二条冻结结论')).length).toBeGreaterThan(0)
    expect(requests.at(-1)).toEqual({ method: 'GET', path: '/api/v1/research-runs/run-2' })
  })

  it('does not expose overview-only secondary navigation on workbench or archive routes', async () => {
    const first = renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    await screen.findByText('贵州茅台')
    expect(screen.queryByRole('link', { name: '扫描状态' })).not.toBeInTheDocument()
    first.unmount()
    renderWithQuery(<ArchivePage />)
    await screen.findByText('deepseek-v4-pro')
    expect(screen.queryByRole('link', { name: '候选列表' })).not.toBeInTheDocument()
  })

  it('displays remaining trial brief quota in workbench and blocks submission with modal when exhausted', async () => {
    server.use(
      http.get(/\/api\/v1\/auth\/me$/, () => HttpResponse.json({
        data: {
          user_id: 'u-cloud',
          email: 'cloud@example.com',
          display_name: 'CloudUser',
          role: 'user',
          brief_quota: { total: 5, used: 5, reserved: 0, remaining: 0, unlimited: false },
        },
        error: null,
      })),
    )
    useAuthStore.getState().setAuthMode(true, 'cloud', 5)
    useAuthStore.getState().setSession('user-jwt', {
      user_id: 'u-cloud',
      email: 'cloud@example.com',
      display_name: 'CloudUser',
      role: 'user',
      brief_quota: { total: 5, used: 5, reserved: 0, remaining: 0, unlimited: false },
    })

    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    await screen.findByText('贵州茅台')
    expect(screen.getByText('试用额度已用完')).toBeVisible()
    expect(screen.getByText('0/5')).toBeVisible()

    fireEvent.click(screen.getByRole('button', { name: '生成深度研究简报' }))
    expect((await screen.findAllByText('免费试用次数已用完')).length).toBeGreaterThan(0)
    expect(requests.some((r) => r.method === 'POST' && r.path.includes('research-runs'))).toBe(false)
  })

  it('refreshes refunded cloud quota on workbench entry and ignores stale /auth/me responses after account switch', async () => {
    let resolveFirstMe!: () => void
    let meCalls = 0
    server.use(
      http.get(/\/api\/v1\/auth\/me$/, async () => {
        meCalls += 1
        if (meCalls === 1) {
          await new Promise<void>((resolve) => { resolveFirstMe = resolve })
          return HttpResponse.json({
            data: {
              user_id: 'u-alice',
              email: 'alice@example.com',
              display_name: 'Alice',
              role: 'user',
              brief_quota: { total: 5, used: 4, reserved: 0, remaining: 1, unlimited: false },
            },
            error: null,
          })
        }
        return HttpResponse.json({
          data: {
            user_id: 'u-bob',
            email: 'bob@example.com',
            display_name: 'Bob',
            role: 'user',
            brief_quota: { total: 5, used: 1, reserved: 0, remaining: 4, unlimited: false },
          },
          error: null,
        })
      }),
    )

    useAuthStore.getState().setAuthMode(true, 'cloud', 5)
    useAuthStore.getState().setSession('jwt-alice', {
      user_id: 'u-alice',
      email: 'alice@example.com',
      display_name: 'Alice',
      role: 'user',
      brief_quota: { total: 5, used: 4, reserved: 1, remaining: 0, unlimited: false },
    })

    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    await screen.findByText('贵州茅台')
    await waitFor(() => expect(meCalls).toBe(1))

    // Switch account to Bob BEFORE Alice's in-flight /auth/me resolves
    useAuthStore.getState().setSession('jwt-bob', {
      user_id: 'u-bob',
      email: 'bob@example.com',
      display_name: 'Bob',
      role: 'user',
      brief_quota: { total: 5, used: 1, reserved: 1, remaining: 3, unlimited: false },
    })

    // Bob's workbench effect refreshes his refunded quota (3 -> 4)
    await waitFor(() => expect(useAuthStore.getState().user?.brief_quota?.remaining).toBe(4))

    // Now Alice's stale /auth/me finally resolves — must NOT overwrite Bob's profile or quota
    resolveFirstMe()
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(useAuthStore.getState().user?.user_id).toBe('u-bob')
    expect(useAuthStore.getState().user?.display_name).toBe('Bob')
    expect(useAuthStore.getState().user?.brief_quota?.remaining).toBe(4)
  })

  it('hides directional verdict tag and displays integrity note in workbench recent briefs when debate_complete is false', async () => {
    server.use(
      http.get(/\/api\/v1\/stocks\/600519\.SH\/workbench$/, () => HttpResponse.json({
        data: {
          ...workbenchPayload.data,
          recent_briefs: [
            {
              run_id: 'run-incomplete-1',
              created_at: '2026-12-23T16:25:48',
              model_name: 'deepseek-flash',
              prompt_version: 'debate-v3-r3@institutional_balanced',
              snapshot_state: 'valid',
              risk_level: 'medium',
              verdict_winner: 'bull',
              debate_complete: false,
              debate_integrity_note: '空方第 1 轮引用校验未通过，未完成双边辩论。已保留领域分析和多方观点，本次不作多空比较。',
              final_summary: '多头全面胜出，强烈看好。',
            },
            {
              run_id: 'run-incomplete-no-note',
              created_at: '2026-12-23T16:20:00',
              model_name: 'deepseek-flash',
              prompt_version: 'debate-v3-r3@institutional_balanced',
              snapshot_state: 'valid',
              risk_level: 'medium',
              verdict_winner: 'bull',
              debate_complete: false,
              debate_integrity_note: null,
              final_summary: '不应泄露的方向性旧摘要。',
            },
          ],
        },
        error: null,
      })),
    )

    renderWithQuery(<WorkbenchPage />, '/workbench/600519.SH')
    await screen.findByText('贵州茅台')
    expect(await screen.findAllByText('双边辩论未完成')).toHaveLength(2)
    expect(screen.getByText(/空方第 1 轮引用校验未通过/)).toBeVisible()
    expect(screen.getByText('双边辩论未完成，已保留领域分析与可核验单边观点，本次不作多空比较。')).toBeVisible()
    expect(screen.queryByText('多头占优')).not.toBeInTheDocument()
    expect(screen.queryByText('多头全面胜出，强烈看好。')).not.toBeInTheDocument()
    expect(screen.queryByText('不应泄露的方向性旧摘要。')).not.toBeInTheDocument()
  })
})
