import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { MemoryRouter } from 'react-router-dom'

import { SettingsPage } from './SettingsPage'
import { isRuntimeConfig } from '../../api/parsers'
import { setDataAdapter, resetDataAdapter, type DataAdapter } from '../../app/dataBoundary'
import type { RuntimeConfig } from '../../types/api'

const initialConfig: RuntimeConfig = {
  llm_enabled: true,
  llm_base_url: 'https://api.deepseek.com',
  llm_model: 'deepseek-flash',
  has_llm_api_key: true,
  llm_api_key_masked: 'sk-d****9999',
  llm_api_key_source: 'env',
  llm_timeout_seconds: 180,
  llm_max_tokens: 8192,
  llm_thinking_mode: 'auto',
  llm_debate_rounds: 2,
  has_tushare_token: true,
  tushare_token_masked: 'ts-e****1234',
  tushare_token_source: 'env',
  updated_at: null,
  presets: [
    { id: 'deepseek', label: 'DeepSeek', base_url: 'https://api.deepseek.com', default_model: 'deepseek-flash', models: ['deepseek-flash', 'deepseek-v4-pro'] },
    { id: 'dashscope', label: '通义千问 (DashScope)', base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1', default_model: 'qwen-plus', models: ['qwen-plus', 'qwen-max'] },
    { id: 'custom', label: '自定义 OpenAI 兼容', base_url: '', default_model: '', models: [] },
  ],
}

const initialAgentStrategies = {
  active_pack_id: 'institutional_balanced',
  active_version_tag: 'institutional_balanced@1.0.0:abc12345',
  role_labels: {
    technical_analyst: '技术面分析师',
    fundamental_analyst: '基本面分析师',
    news_event_analyst: '公告与新闻分析师',
    bull_researcher: '多头研究员 (Bull)',
    bear_researcher: '空头风控研究员 (Bear)',
    research_manager: '综合裁判 (Manager)',
  },
  role_overrides: {},
  packs: [
    {
      pack_id: 'institutional_balanced',
      version: '1.0.0',
      display_name: '机构均衡研报派',
      description: '默认均衡框架。',
      changelog: 'v1.0.0',
      recommended_debate_rounds: 2,
      builtin: true,
      fingerprint: 'abc1234567890123',
      version_tag: 'institutional_balanced@1.0.0:abc12345',
      roles: {
        technical_analyst: { role_name: 'technical_analyst', persona_title: '技术分析师', methodology: '分析均线与成交量。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
        fundamental_analyst: { role_name: 'fundamental_analyst', persona_title: '基本面分析师', methodology: '分析财报与估值。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
        news_event_analyst: { role_name: 'news_event_analyst', persona_title: '新闻分析师', methodology: '分析官方公告。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
        bull_researcher: { role_name: 'bull_researcher', persona_title: '多头研究员', methodology: '构建多头逻辑。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
        bear_researcher: { role_name: 'bear_researcher', persona_title: '空头研究员', methodology: '执行风控审查。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
        research_manager: { role_name: 'research_manager', persona_title: '综合裁判', methodology: '中立裁决分歧。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
      },
    },
    {
      pack_id: 'momentum_catalyst',
      version: '1.0.0',
      display_name: '趋势动量催化派',
      description: '偏重右侧趋势与事件催化。',
      changelog: 'v1.0.0',
      recommended_debate_rounds: 2,
      builtin: true,
      fingerprint: 'def1234567890123',
      version_tag: 'momentum_catalyst@1.0.0:def12345',
      roles: {
        technical_analyst: { role_name: 'technical_analyst', persona_title: '动量分析师', methodology: '聚焦均线共振。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
        fundamental_analyst: { role_name: 'fundamental_analyst', persona_title: '底线核查员', methodology: '核查财报增速。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
        news_event_analyst: { role_name: 'news_event_analyst', persona_title: '催化研究员', methodology: '梳理催化公告。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
        bull_researcher: { role_name: 'bull_researcher', persona_title: '动量多头', methodology: '挖掘右侧共振。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
        bear_researcher: { role_name: 'bear_researcher', persona_title: '筹码风控', methodology: '排查放量滞涨。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
        research_manager: { role_name: 'research_manager', persona_title: '动量裁判', methodology: '评估趋势持续性。', checklist: [], debate_stance_rules: '', evidence_priorities: [], invalidation_focus: '' },
      },
    },
  ],
}

const initialScoringStrategies = {
  active_strategy_id: 'attention_v4_a_share_balanced',
  active_policy_version: 'attention-v4-balanced',
  active_fingerprint: '4455667788990011',
  registered_calculators: [
    'tv_26_v1',
    'fundamental_nonfin_v1',
    'valuation_exact_peer_v1',
    'event_official_v1',
    'liquidity_position_v1',
    'risk_lowvol_v1',
  ],
  strategies: [
    {
      strategy_id: 'attention_v4_short_momentum',
      version: '4.0.0',
      policy_version: 'attention-v4-short-momentum',
      display_name: '短线动量防追高',
      description: '技术 55% + 量位防线 25% + 基本面 10% + 估值 10%。',
      changelog: 'v4.0.0',
      style: 'momentum',
      builtin: true,
      fingerprint: '1122334455667788',
      weights: { technical: 55, liquidity_position: 25, fundamental: 10, valuation: 10 },
      factors: [],
      event_modifier: {},
      neutral_anchor: 50,
      rating_thresholds: { strong_bull: 76, bull: 56, neutral: 45, bear: 25 },
      coverage_caps: {},
      deep_research_threshold: 56,
      risk_penalty_max: 25,
      hard_risk_policy_version: 'hard-risk-v1',
    },
    {
      strategy_id: 'attention_v4_a_share_balanced',
      version: '4.0.0',
      policy_version: 'attention-v4-balanced',
      display_name: '中线防追高均衡',
      description: '引入 15% 量位防线过滤低流动性陷阱与高位急涨。',
      changelog: 'v4.0.0',
      style: 'balanced',
      builtin: true,
      fingerprint: '4455667788990011',
      weights: { technical: 40, liquidity_position: 15, fundamental: 25, valuation: 20 },
      factors: [],
      event_modifier: {},
      neutral_anchor: 50,
      rating_thresholds: { strong_bull: 76, bull: 56, neutral: 45, bear: 25 },
      coverage_caps: {},
      deep_research_threshold: 56,
      risk_penalty_max: 25,
      hard_risk_policy_version: 'hard-risk-v1',
    },
    {
      strategy_id: 'attention_v4_value_lowvol',
      version: '4.0.0',
      policy_version: 'attention-v4-value-lowvol',
      display_name: '长线价值低波防守',
      description: '基本面 35% + 估值 25% + 低波回撤 25% + 技术 15%。',
      changelog: 'v4.0.0',
      style: 'value',
      builtin: true,
      fingerprint: '8877665544332211',
      weights: { fundamental: 35, valuation: 25, risk_lowvol: 25, technical: 15 },
      factors: [],
      event_modifier: {},
      neutral_anchor: 50,
      rating_thresholds: { strong_bull: 74, bull: 56, neutral: 45, bear: 25 },
      coverage_caps: {},
      deep_research_threshold: 56,
      risk_penalty_max: 25,
      hard_risk_policy_version: 'hard-risk-v1',
    },
  ],
}

const requests: Array<{ method: string; path: string; body?: unknown }> = []

const server = setupServer(
  http.get(/\/api\/v1\/operations\/runtime-config$/, ({ request }) => {
    requests.push({ method: request.method, path: new URL(request.url).pathname })
    return HttpResponse.json({ data: initialConfig, error: null })
  }),
  http.post(/\/api\/v1\/operations\/runtime-config$/, async ({ request }) => {
    const body = await request.json() as Record<string, unknown>
    requests.push({ method: request.method, path: new URL(request.url).pathname, body })
    return HttpResponse.json({
      data: {
        ...initialConfig,
        llm_enabled: typeof body.llm_enabled === 'boolean' ? body.llm_enabled : initialConfig.llm_enabled,
        llm_base_url: typeof body.llm_base_url === 'string' ? body.llm_base_url : initialConfig.llm_base_url,
        llm_model: typeof body.llm_model === 'string' ? body.llm_model : initialConfig.llm_model,
        llm_api_key_masked: typeof body.llm_api_key === 'string' && body.llm_api_key ? 'sk-n****8888' : initialConfig.llm_api_key_masked,
        llm_api_key_source: typeof body.llm_api_key === 'string' && body.llm_api_key ? 'saved' : initialConfig.llm_api_key_source,
        tushare_token_masked: typeof body.tushare_token === 'string' && body.tushare_token ? 'ts-n****5678' : initialConfig.tushare_token_masked,
        tushare_token_source: typeof body.tushare_token === 'string' && body.tushare_token ? 'saved' : initialConfig.tushare_token_source,
        updated_at: '2026-12-09T20:05:00',
      },
      error: null,
    })
  }),
  http.post(/\/api\/v1\/operations\/runtime-config\/test-llm$/, async ({ request }) => {
    const body = await request.json()
    requests.push({ method: request.method, path: new URL(request.url).pathname, body })
    return HttpResponse.json({
      data: {
        ok: true,
        target: 'llm',
        provider_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
        model: 'qwen-plus',
        latency_ms: 215,
        message: '连接成功，模型 qwen-plus 正常响应（215 ms）。',
        error_code: null,
      },
      error: null,
    })
  }),
  http.post(/\/api\/v1\/operations\/runtime-config\/test-tushare$/, async ({ request }) => {
    const body = await request.json()
    requests.push({ method: request.method, path: new URL(request.url).pathname, body })
    return HttpResponse.json({
      data: {
        ok: true,
        target: 'tushare',
        provider_url: 'https://api.tushare.pro',
        model: null,
        latency_ms: 168,
        message: 'Tushare Token 验证成功，基础行情接口已连通（返回 1 条，168 ms）。',
        error_code: null,
      },
      error: null,
    })
  }),
  http.get(/\/api\/v1\/operations\/agent-strategies$/, ({ request }) => {
    requests.push({ method: request.method, path: new URL(request.url).pathname })
    return HttpResponse.json({ data: initialAgentStrategies, error: null })
  }),
  http.post(/\/api\/v1\/operations\/agent-strategies\/active$/, async ({ request }) => {
    const body = await request.json() as Record<string, unknown>
    requests.push({ method: request.method, path: new URL(request.url).pathname, body })
    return HttpResponse.json({
      data: { ...initialAgentStrategies, active_pack_id: String(body.pack_id ?? 'momentum_catalyst') },
      error: null,
    })
  }),
  http.get(/\/api\/v1\/operations\/scoring-strategies$/, ({ request }) => {
    requests.push({ method: request.method, path: new URL(request.url).pathname })
    return HttpResponse.json({ data: initialScoringStrategies, error: null })
  }),
  http.post(/\/api\/v1\/operations\/scoring-strategies\/activate$/, async ({ request }) => {
    const body = await request.json() as { strategy_id: string }
    requests.push({ method: request.method, path: new URL(request.url).pathname, body })
    const selected = initialScoringStrategies.strategies.find((s) => s.strategy_id === body.strategy_id)
    return HttpResponse.json({
      data: {
        ...initialScoringStrategies,
        active_strategy_id: body.strategy_id,
        active_policy_version: selected?.policy_version ?? initialScoringStrategies.active_policy_version,
        active_fingerprint: selected?.fingerprint ?? initialScoringStrategies.active_fingerprint,
      },
      error: null,
    })
  }),
)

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
  getHealth: async () => ({ schema_ready: true, daily_bar_count: 42, latest_cache_at: '2026-12-08T18:00:00', latest_scheduled_scan: null, state: 'cache_ready', app_version: '0.4.0' }),
  getLatestScan: async () => ({ latest_scheduled_scan: null }),
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<MemoryRouter><QueryClientProvider client={client}><SettingsPage /></QueryClientProvider></MemoryRouter>)
}

beforeEach(() => {
  requests.length = 0
  server.listen({ onUnhandledRequest: 'error' })
  setDataAdapter(adapter)
})

afterEach(() => {
  cleanup()
  server.resetHandlers()
  server.close()
  resetDataAdapter()
})

describe('SettingsPage', () => {
  it('loads cache health and masked LLM/Tushare settings via GET only without calling probes', async () => {
    renderPage()
    expect(await screen.findByText('本地部署工作台 · 自有凭证模式')).toBeVisible()
    expect(screen.getByText('大模型与 API Key 配置')).toBeVisible()
    expect(screen.getByText(/sk-d\*\*\*\*9999/)).toBeVisible()
    expect(screen.getByText(/ts-e\*\*\*\*1234/)).toBeVisible()
    expect(screen.getByText('42')).toBeVisible()
    expect(screen.queryByLabelText('最大输出 Token')).toBeNull()
    expect(screen.getByText(/自动额度 8,192 tok/)).toBeVisible()
    expect(requests.every((r) => r.method === 'GET')).toBe(true)
  })

  it('applies provider preset, saves LLM & Tushare config, and runs explicit connection tests', async () => {
    renderPage()
    await screen.findByText('大模型与 API Key 配置')

    // Apply DashScope preset
    fireEvent.click(screen.getByRole('button', { name: '通义千问 (DashScope)' }))
    expect(screen.getByLabelText('API Base URL')).toHaveValue('https://dashscope.aliyuncs.com/compatible-mode/v1')
    expect(screen.getByLabelText('模型名称')).toHaveValue('qwen-plus')

    // Fill draft API key and test LLM connection
    fireEvent.change(screen.getByLabelText('API Key'), { target: { value: 'sk-new-secret-8888' } })
    fireEvent.click(screen.getByRole('button', { name: '测试大模型连接' }))
    expect(await screen.findByText(/连接成功，模型 qwen-plus 正常响应/)).toBeVisible()

    // Save LLM config
    fireEvent.click(screen.getByRole('button', { name: '保存大模型配置' }))
    await waitFor(() => {
      expect(requests).toContainEqual(expect.objectContaining({
        method: 'POST',
        path: '/api/v1/operations/runtime-config',
        body: expect.objectContaining({
          llm_base_url: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
          llm_model: 'qwen-plus',
          llm_api_key: 'sk-new-secret-8888',
        }),
      }))
    })

    // Fill Tushare token, test and save
    fireEvent.change(screen.getByLabelText('Tushare Token'), { target: { value: 'ts-new-token-5678' } })
    fireEvent.click(screen.getByRole('button', { name: '测试 Tushare 连接' }))
    expect(await screen.findByText(/Tushare Token 验证成功/)).toBeVisible()

    fireEvent.click(screen.getByRole('button', { name: '保存数据源配置' }))
    await waitFor(() => {
      expect(requests).toContainEqual(expect.objectContaining({
        method: 'POST',
        path: '/api/v1/operations/runtime-config',
        body: expect.objectContaining({ tushare_token: 'ts-new-token-5678' }),
      }))
    })
  })

  it('switches Agent preset strategies and switches server-cached scoring strategy without shadow diff', async () => {
    renderPage()
    expect(await screen.findByText('Agent 预设策略与角色配置')).toBeVisible()
    expect(await screen.findByText('确定性评分策略')).toBeVisible()
    expect(screen.getByText('量位防线 15%')).toBeVisible()
    expect(screen.queryByRole('button', { name: /影子对比预览/ })).not.toBeInTheDocument()

    // Switch Agent strategy pack to momentum_catalyst
    fireEvent.click(screen.getByRole('button', { name: /趋势动量催化派/ }))
    fireEvent.click(screen.getByRole('button', { name: '保存 Agent 策略' }))
    await waitFor(() => {
      expect(requests).toContainEqual(expect.objectContaining({
        method: 'POST',
        path: '/api/v1/operations/agent-strategies/active',
        body: expect.objectContaining({ pack_id: 'momentum_catalyst' }),
      }))
    })

    // Switch active scoring strategy directly to short-term cached strategy
    fireEvent.click(screen.getByRole('button', { name: /短线动量防追高/ }))
    fireEvent.click(screen.getByRole('button', { name: '切换为此策略' }))
    await waitFor(() => {
      expect(requests).toContainEqual(expect.objectContaining({
        method: 'POST',
        path: '/api/v1/operations/scoring-strategies/activate',
        body: expect.objectContaining({ strategy_id: 'attention_v4_short_momentum' }),
      }))
    })
  })

  it('validates RuntimeConfig brief_quota.remaining presence and rejects platform tushare_token_source', () => {
    expect(isRuntimeConfig({
      ...initialConfig,
      brief_quota: { total: 5, used: 1, reserved: 0, remaining: 4, unlimited: false },
    })).toBe(true)
    expect(isRuntimeConfig({
      ...initialConfig,
      brief_quota: { total: 5, used: 1, reserved: 0, unlimited: false },
    })).toBe(false)
    expect(isRuntimeConfig({
      ...initialConfig,
      tushare_token_source: 'platform',
    })).toBe(false)
  })
})
