import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { MemoryRouter } from 'react-router-dom'

import { SettingsPage } from './SettingsPage'
import { setDataAdapter, resetDataAdapter, type DataAdapter } from '../../app/dataBoundary'
import type { RuntimeConfig } from '../../types/api'

const initialConfig: RuntimeConfig = {
  llm_enabled: true,
  llm_base_url: 'https://api.deepseek.com',
  llm_model: 'deepseek-flash',
  has_llm_api_key: true,
  llm_api_key_masked: 'sk-d****9999',
  llm_api_key_source: 'env',
  llm_timeout_seconds: 90,
  llm_max_tokens: 4096,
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
    expect(await screen.findByText('大模型与 API Key 配置')).toBeVisible()
    expect(screen.getByText(/sk-d\*\*\*\*9999/)).toBeVisible()
    expect(screen.getByText(/ts-e\*\*\*\*1234/)).toBeVisible()
    expect(screen.getByText('42')).toBeVisible()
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
})
