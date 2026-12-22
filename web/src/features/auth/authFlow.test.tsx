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

  it('renders cloud quota + 1~2 debate rounds and hides credentials, import/export, role tuning, and operations for non-admin cloud users', async () => {
    setDataAdapter(baseAdapter)
    useAuthStore.getState().setAuthMode(true, 'cloud', 5)
    useAuthStore.getState().setSession('user-jwt', {
      user_id: 'u-2',
      email: 'bob@example.com',
      display_name: 'Bob',
      role: 'user',
      brief_quota: { total: 5, used: 2, reserved: 0, remaining: 3, unlimited: false },
    })

    const posted: Array<{ path: string; body: unknown }> = []
    server.use(
      http.get(/\/api\/v1\/operations\/runtime-config$/, () => HttpResponse.json({
        data: {
          deployment_mode: 'cloud',
          llm_managed_by_platform: true,
          max_debate_rounds: 2,
          can_manage_credentials: false,
          can_customize_strategies: false,
          brief_quota: { total: 5, used: 2, reserved: 0, remaining: 3, unlimited: false },
          llm_enabled: true,
          llm_base_url: '',
          llm_model: '云端托管模型',
          has_llm_api_key: true,
          llm_api_key_masked: null,
          llm_api_key_source: 'platform',
          llm_timeout_seconds: 180,
          llm_max_tokens: 8192,
          llm_thinking_mode: 'auto',
          llm_debate_rounds: 2,
          has_tushare_token: false,
          tushare_token_masked: null,
          tushare_token_source: 'unset',
          updated_at: null,
          presets: [],
        },
        error: null,
      })),
      http.post(/\/api\/v1\/operations\/runtime-config$/, async ({ request }) => {
        const body = await request.json() as Record<string, unknown>
        posted.push({ path: '/api/v1/operations/runtime-config', body })
        return HttpResponse.json({
          data: {
            deployment_mode: 'cloud',
            llm_managed_by_platform: true,
            max_debate_rounds: 2,
            can_manage_credentials: false,
            can_customize_strategies: false,
            brief_quota: { total: 5, used: 2, reserved: 0, remaining: 3, unlimited: false },
            llm_enabled: true,
            llm_base_url: '',
            llm_model: '云端托管模型',
            has_llm_api_key: true,
            llm_api_key_masked: null,
            llm_api_key_source: 'platform',
            llm_timeout_seconds: 180,
            llm_max_tokens: 8192,
            llm_thinking_mode: 'auto',
            llm_debate_rounds: Number(body.llm_debate_rounds ?? 1),
            has_tushare_token: false,
            tushare_token_masked: null,
            tushare_token_source: 'unset',
            updated_at: null,
            presets: [],
          },
          error: null,
        })
      }),
      http.get(/\/api\/v1\/operations\/agent-strategies$/, () => HttpResponse.json({
        data: {
          can_customize: false,
          can_export: false,
          ota_managed: true,
          active_pack_id: 'institutional_balanced',
          active_version_tag: 'institutional_balanced@1.1.0:abc12345',
          role_labels: { research_manager: '综合裁判' },
          role_overrides: {},
          packs: [
            {
              pack_id: 'institutional_balanced',
              version: '1.1.0',
              display_name: '机构均衡研报派',
              description: '默认均衡框架。',
              changelog: '',
              recommended_debate_rounds: 2,
              builtin: true,
              fingerprint: 'abc12345',
              version_tag: 'institutional_balanced@1.1.0:abc12345',
              roles: { research_manager: { role_name: 'research_manager', persona_title: '综合裁判', methodology: '' } },
            },
            {
              pack_id: 'momentum_catalyst',
              version: '1.1.0',
              display_name: '趋势动量催化派',
              description: '趋势催化视角。',
              changelog: '',
              recommended_debate_rounds: 2,
              builtin: true,
              fingerprint: 'def12345',
              version_tag: 'momentum_catalyst@1.1.0:def12345',
              roles: { research_manager: { role_name: 'research_manager', persona_title: '动量裁判', methodology: '' } },
            },
          ],
        },
        error: null,
      })),
      http.post(/\/api\/v1\/operations\/agent-strategies\/active$/, async ({ request }) => {
        const body = await request.json()
        posted.push({ path: '/api/v1/operations/agent-strategies/active', body })
        return HttpResponse.json({
          data: {
            can_customize: false,
            can_export: false,
            ota_managed: true,
            active_pack_id: 'momentum_catalyst',
            active_version_tag: 'momentum_catalyst@1.1.0:def12345',
            role_labels: {},
            role_overrides: {},
            packs: [],
          },
          error: null,
        })
      }),
      http.get(/\/api\/v1\/operations\/scoring-strategies$/, () => HttpResponse.json({
        data: {
          can_customize: false,
          can_export: false,
          ota_managed: true,
          active_strategy_id: 'attention_v4_a_share_balanced',
          active_policy_version: 'attention-v4-balanced',
          active_fingerprint: 'abc',
          registered_calculators: [],
          strategies: [
            {
              strategy_id: 'attention_v4_a_share_balanced',
              version: '4.0.0',
              policy_version: 'attention-v4-balanced',
              display_name: '中线防追高均衡',
              description: '默认均衡。',
              changelog: '',
              style: 'balanced',
              builtin: true,
              fingerprint: 'abc',
              weights: { technical: 40, fundamental: 25, valuation: 20, liquidity_position: 15 },
              factors: [],
              event_modifier: {},
              neutral_anchor: 50,
              rating_thresholds: {},
              coverage_caps: {},
              deep_research_threshold: 0,
              risk_penalty_max: 0,
              hard_risk_policy_version: '',
            },
          ],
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

    expect(await screen.findByText('云端研究简报额度与辩论深度')).toBeVisible()
    expect(screen.getByText('云端大模型已就绪')).toBeVisible()
    expect(screen.getByText('剩余免费试用简报')).toBeVisible()
    expect(screen.getByText('1 轮 · 快速立论')).toBeVisible()
    expect(screen.getByText('2 轮 · 标准交锋')).toBeVisible()
    expect(screen.queryByText('3 轮 · 深度辩论')).toBeNull()

    // Credential forms, strategy import/export, role tuning, and admin panels are hidden
    expect(screen.queryByText('大模型与 API Key 配置')).toBeNull()
    expect(screen.queryByLabelText('API Key')).toBeNull()
    expect(screen.queryByLabelText('Tushare Token')).toBeNull()
    expect(screen.queryByText(/内测邀请码管理/)).toBeNull()
    expect(screen.queryByText(/用户与简报试用额度管理/)).toBeNull()
    expect(screen.queryByRole('button', { name: '导入策略包 JSON' })).toBeNull()
    expect(screen.queryByRole('button', { name: '导出策略包 JSON' })).toBeNull()
    expect(screen.queryByRole('button', { name: '恢复默认' })).toBeNull()
    expect(screen.queryByRole('button', { name: '导入新策略 JSON' })).toBeNull()
    expect(screen.queryByRole('button', { name: '导出策略 JSON' })).toBeNull()
    expect(screen.queryByText(/展开 6 个 Agent/)).toBeNull()
    expect(screen.queryByText(/打开运维台账/)).toBeNull()
    expect(screen.getByRole('button', { name: '切换为此策略' })).toBeInTheDocument()

    // Debate rounds save sends only { llm_debate_rounds: 1 }
    fireEvent.click(screen.getByText('1 轮 · 快速立论'))
    fireEvent.click(screen.getByRole('button', { name: '保存辩论偏好' }))
    await waitFor(() => {
      expect(posted).toContainEqual({
        path: '/api/v1/operations/runtime-config',
        body: { llm_debate_rounds: 1 },
      })
    })

    // Built-in Agent style switch sends pack_id without role_overrides
    fireEvent.click(screen.getByRole('button', { name: /趋势动量催化派/ }))
    fireEvent.click(screen.getByRole('button', { name: '切换为此分析风格' }))
    await waitFor(() => {
      expect(posted).toContainEqual({
        path: '/api/v1/operations/agent-strategies/active',
        body: { pack_id: 'momentum_catalyst' },
      })
    })
  })

  it('shows Cloud Admin hosted config, InviteCodesCard, and UserQuotasCard for admins in cloud mode', async () => {
    setDataAdapter(baseAdapter)
    useAuthStore.getState().setAuthMode(true, 'cloud', 5)
    useAuthStore.getState().setSession('admin-jwt', {
      user_id: 'admin-1',
      email: 'admin@example.com',
      display_name: '管理员',
      role: 'admin',
      brief_quota: { total: 0, used: 0, reserved: 0, remaining: null, unlimited: true },
    })

    const invites = [
      {
        code: 'FS-BETA-0001', max_uses: 5, used_count: 1, note: '首批内测',
        expires_at: null, revoked_at: null, created_at: '2026-12-15T10:00:00', active: true,
        initial_brief_quota: 8,
      },
    ]
    const users = [
      {
        user_id: 'u-2',
        email: 'bob@example.com',
        display_name: 'Bob',
        role: 'user',
        brief_quota: { total: 5, used: 1, reserved: 0, remaining: 4, unlimited: false },
        is_active: true,
        invited_by_code: 'FS-BETA-0001',
        created_at: '2026-12-15T10:00:00',
        last_login_at: null,
      },
    ]
    const quotaAdjustCalls: Array<Record<string, unknown>> = []

    server.use(
      http.get(/\/api\/v1\/operations\/runtime-config$/, () => HttpResponse.json({
        data: {
          deployment_mode: 'cloud',
          llm_managed_by_platform: false,
          max_debate_rounds: 3,
          can_manage_credentials: true,
          can_customize_strategies: true,
          brief_quota: { total: 0, used: 0, reserved: 0, remaining: null, unlimited: true },
          llm_enabled: true, llm_base_url: 'https://api.deepseek.com', llm_model: 'deepseek-flash',
          has_llm_api_key: true, llm_api_key_masked: 'sk-p****9999', llm_api_key_source: 'saved',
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
      http.get(/\/api\/v1\/auth\/users$/, () => HttpResponse.json({
        data: { items: users }, error: null,
      })),
      http.post(/\/api\/v1\/auth\/users\/u-2\/quota$/, async ({ request }) => {
        const body = await request.json() as Record<string, unknown>
        quotaAdjustCalls.push(body)
        return HttpResponse.json({
          data: {
            ...users[0],
            brief_quota: { total: 10, used: 1, reserved: 0, remaining: 9, unlimited: false },
          },
          error: null,
        })
      }),
    )

    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <MemoryRouter>
        <QueryClientProvider client={client}>
          <SettingsPage />
        </QueryClientProvider>
      </MemoryRouter>,
    )

    expect(await screen.findByText('云端平台大模型托管配置（全站共享）')).toBeVisible()
    expect(await screen.findByText('内测邀请码管理（管理员）')).toBeVisible()
    expect(await screen.findByText('用户与简报试用额度管理（管理员）')).toBeVisible()
    expect((await screen.findAllByText('FS-BETA-0001')).length).toBeGreaterThanOrEqual(2)
    expect(screen.getByText('8 次')).toBeVisible()
    expect(await screen.findByText('bob@example.com')).toBeVisible()
    expect(screen.getByText(/ts-a\*\*\*\*9999/)).toBeVisible()

    fireEvent.click(screen.getByRole('button', { name: /调整额度/ }))
    expect(await screen.findByText('调整简报额度 · Bob')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /确.*认.*调.*整|确认调整/ }))
    await waitFor(() => {
      expect(quotaAdjustCalls).toContainEqual({ delta: 5, note: '' })
    })
  })
})
