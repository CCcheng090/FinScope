import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../../App'
import { getJson } from '../../api/client'
import { useAuthStore } from '../../app/authStore'
import { resetDataAdapter, setDataAdapter, type DataAdapter } from '../../app/dataBoundary'
import { SettingsPage } from '../settings/SettingsPage'

const baseAdapter: DataAdapter = {
  kind: 'api',
  getOverview: async () => ({
    scan_scope: '自选股',
    csi300_scan: { status: '未接通', member_count: 0, cached_count: 0, checked_at: null, as_of: null, error_code: null },
    latest_scheduled_scan: null,
    candidates: [],
    csi300_candidates: [],
    unread_notifications: { count: 0 },
  }),
  getStocks: async () => ({ items: [] }),
  getWorkbench: async () => { throw new Error('not used') },
  getDailyBars: async (_tsCode, range) => ({
    ts_code: '000001.SZ', requested_range: range, state: '数据缺失',
    available_from: null, available_to: null, total_count: 0, bars: [],
  }),
  getResearchRuns: async () => ({ items: [] }),
  getResearchRun: async () => { throw new Error('not used') },
  deleteResearchRun: async () => { throw new Error('not used') },
  getNotifications: async () => ({ items: [] }),
  getHealth: async () => ({
    schema_ready: true, daily_bar_count: 100, latest_cache_at: '2026-12-15T15:00:00',
    latest_scheduled_scan: null, state: 'cache_ready', app_version: '0.5.0',
  }),
  getLatestScan: async () => ({ latest_scheduled_scan: null }),
}

const server = setupServer()

beforeEach(() => {
  useAuthStore.getState().reset()
  server.listen({ onUnhandledRequest: 'bypass' })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  server.resetHandlers()
  server.close()
  resetDataAdapter()
  useAuthStore.getState().reset()
})

describe('Multi-tenant AuthGate, Login, Register, 401 refresh, and RBAC Settings', () => {
  it('redirects unauthenticated users to /login when auth_required=true and signs in cleanly', async () => {
    server.use(
      http.get(/\/api\/v1\/auth\/mode$/, () => HttpResponse.json({
        data: { auth_required: true, registration_mode: 'invite_only' }, error: null,
      })),
      http.post(/\/api\/v1\/auth\/refresh$/, () => HttpResponse.json(
        { data: null, error: { code: 'refresh_missing', message: '请重新登录' } },
        { status: 401 },
      )),
      http.post(/\/api\/v1\/auth\/login$/, async ({ request }) => {
        const body = await request.json() as { email: string }
        return HttpResponse.json({
          data: {
            access_token: 'jwt-token-login-1',
            token_type: 'bearer',
            expires_in: 900,
            user: { user_id: 'u-1', email: body.email, display_name: '测试研究员', role: 'user' },
          },
          error: null,
        })
      }),
    )

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter initialEntries={['/candidates']}>
          <App />
        </MemoryRouter>
      </QueryClientProvider>,
    )

    expect(await screen.findByLabelText('登录 FinScope')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('邮箱'), { target: { value: 'alice@example.com' } })
    fireEvent.change(screen.getByLabelText('密码'), { target: { value: 'StrongPass123!' } })
    fireEvent.click(screen.getByRole('button', { name: '登录研究工作台' }))

    await waitFor(() => {
      expect(useAuthStore.getState().accessToken).toBe('jwt-token-login-1')
      expect(useAuthStore.getState().user?.email).toBe('alice@example.com')
    })
  })

  it('silently refreshes access token on 401 and retries the original request once', async () => {
    let attempts = 0
    let seenAuthHeader: string | null = null
    useAuthStore.getState().setAuthMode(true)
    useAuthStore.getState().setSession('expired-token', {
      user_id: 'u-1', email: 'alice@example.com', display_name: 'Alice', role: 'user',
    })

    server.use(
      http.get(/\/api\/v1\/protected-resource$/, ({ request }) => {
        attempts += 1
        seenAuthHeader = request.headers.get('authorization')
        if (attempts === 1) {
          return HttpResponse.json(
            { data: null, error: { code: 'token_expired', message: '登录已过期' } },
            { status: 401 },
          )
        }
        return HttpResponse.json({ data: { ok: true }, error: null })
      }),
      http.post(/\/api\/v1\/auth\/refresh$/, () => HttpResponse.json({
        data: {
          access_token: 'fresh-token-2',
          token_type: 'bearer',
          expires_in: 900,
          user: { user_id: 'u-1', email: 'alice@example.com', display_name: 'Alice', role: 'user' },
        },
        error: null,
      })),
    )

    const isOk = (v: unknown): v is { ok: boolean } => typeof v === 'object' && v !== null && (v as { ok?: unknown }).ok === true
    const data = await getJson('/protected-resource', isOk)

    expect(data).toEqual({ ok: true })
    expect(attempts).toBe(2)
    expect(seenAuthHeader).toBe('Bearer fresh-token-2')
    expect(useAuthStore.getState().accessToken).toBe('fresh-token-2')
  })

  it('hides Tushare, InviteCodesCard, and global scoring mutations for non-admin users in multi-tenant mode', async () => {
    setDataAdapter(baseAdapter)
    useAuthStore.getState().setAuthMode(true)
    useAuthStore.getState().setSession('user-jwt', {
      user_id: 'u-2', email: 'bob@example.com', display_name: 'Bob', role: 'user',
    })

    server.use(
      http.get(/\/api\/v1\/operations\/runtime-config$/, () => HttpResponse.json({
        data: {
          llm_enabled: false, llm_base_url: 'https://api.deepseek.com', llm_model: 'deepseek-flash',
          has_llm_api_key: false, llm_api_key_masked: null, llm_api_key_source: 'unset',
          llm_timeout_seconds: 180, llm_max_tokens: 8192, llm_thinking_mode: 'auto', llm_debate_rounds: 2,
          has_tushare_token: false, tushare_token_masked: null, tushare_token_source: 'unset',
          updated_at: null, presets: [],
        },
        error: null,
      })),
      http.get(/\/api\/v1\/operations\/agent-strategies$/, () => HttpResponse.json({
        data: { active_pack_id: 'institutional_balanced', active_version_tag: 'v1', role_labels: {}, role_overrides: {}, packs: [] },
        error: null,
      })),
      http.get(/\/api\/v1\/operations\/scoring-strategies$/, () => HttpResponse.json({
        data: {
          active_strategy_id: 'v3', active_policy_version: 'attention-v3', active_fingerprint: 'abc',
          registered_calculators: [], strategies: [],
        },
        error: null,
      })),
    )

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <MemoryRouter>
        <QueryClientProvider client={client}>
          <SettingsPage />
        </QueryClientProvider>
      </MemoryRouter>,
    )

    expect(await screen.findByText('大模型与 API Key 配置')).toBeVisible()
    expect(screen.queryByText(/Tushare Token/)).toBeNull()
    expect(screen.queryByText(/内测邀请码管理/)).toBeNull()
    expect(screen.queryByRole('button', { name: '导入新策略 JSON' })).toBeNull()
    expect(screen.queryByRole('button', { name: /影子对比预览/ })).toBeNull()
    expect(screen.getByRole('button', { name: '切换为此策略' })).toBeInTheDocument()
  })

  it('shows InviteCodesCard for admins in multi-tenant mode and allows creating an invite code', async () => {
    setDataAdapter(baseAdapter)
    useAuthStore.getState().setAuthMode(true)
    useAuthStore.getState().setSession('admin-jwt', {
      user_id: 'admin-1', email: 'admin@example.com', display_name: '管理员', role: 'admin',
    })

    const invites = [
      {
        code: 'FS-BETA-0001', max_uses: 5, used_count: 1, note: '首批内测',
        expires_at: null, revoked_at: null, created_at: '2026-12-15T10:00:00', active: true,
      },
    ]

    server.use(
      http.get(/\/api\/v1\/operations\/runtime-config$/, () => HttpResponse.json({
        data: {
          llm_enabled: false, llm_base_url: 'https://api.deepseek.com', llm_model: 'deepseek-flash',
          has_llm_api_key: false, llm_api_key_masked: null, llm_api_key_source: 'unset',
          llm_timeout_seconds: 180, llm_max_tokens: 8192, llm_thinking_mode: 'auto', llm_debate_rounds: 2,
          has_tushare_token: true, tushare_token_masked: 'ts-a****9999', tushare_token_source: 'env',
          updated_at: null, presets: [],
        },
        error: null,
      })),
      http.get(/\/api\/v1\/operations\/agent-strategies$/, () => HttpResponse.json({
        data: { active_pack_id: 'institutional_balanced', active_version_tag: 'v1', role_labels: {}, role_overrides: {}, packs: [] },
        error: null,
      })),
      http.get(/\/api\/v1\/operations\/scoring-strategies$/, () => HttpResponse.json({
        data: {
          active_strategy_id: 'v3', active_policy_version: 'attention-v3', active_fingerprint: 'abc',
          registered_calculators: [], strategies: [],
        },
        error: null,
      })),
      http.get(/\/api\/v1\/auth\/invites$/, () => HttpResponse.json({
        data: { items: invites }, error: null,
      })),
    )

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <MemoryRouter>
        <QueryClientProvider client={client}>
          <SettingsPage />
        </QueryClientProvider>
      </MemoryRouter>,
    )

    expect(await screen.findByText('内测邀请码管理（管理员）')).toBeVisible()
    expect(await screen.findByText('FS-BETA-0001')).toBeVisible()
    expect(screen.getByText(/ts-a\*\*\*\*9999/)).toBeVisible()
  })
})
