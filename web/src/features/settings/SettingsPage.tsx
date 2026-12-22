import { useEffect, useState } from 'react'
import { ApiOutlined, CheckCircleOutlined, CloudOutlined, DatabaseOutlined, KeyOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  Button,
  Card,
  Descriptions,
  Input,
  InputNumber,
  Popconfirm,
  Segmented,
  Space,
  Statistic,
  Switch,
  Tag,
  Typography,
  message,
} from 'antd'
import { Link } from 'react-router-dom'
import {
  getAgentStrategies,
  getRuntimeConfig,
  getScoringStrategies,
  testLlmConnection,
  testTushareConnection,
  updateRuntimeConfig,
} from '../../api/operations'
import { ApiRequestError } from '../../api/client'
import { AgentStrategyCard } from './AgentStrategyCard'
import { InviteCodesCard } from './InviteCodesCard'
import { ScoringStrategyCard } from './ScoringStrategyCard'
import { UserQuotasCard } from './UserQuotasCard'
import { useAuthStore } from '../../app/authStore'
import { dataAdapter } from '../../app/dataBoundary'
import { AppShell } from '../../components/layout/AppShell'
import { DataState } from '../../components/ui/DataState'
import type { ConnectionTestResult, CredentialSource, LLMProviderPreset, RuntimeConfig, ThinkingMode } from '../../types/api'

function displayTime(value: string | null) {
  return value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '未记录'
}

function sourceLabel(source: CredentialSource): string {
  if (source === 'saved') return '系统设置'
  if (source === 'env') return '环境变量'
  if (source === 'platform') return '云端托管'
  return '未配置'
}

const REASONING_MODEL_MARKERS = ['reasoner', 'v4-pro', 'r1', 'qwq', 'thinking', 'o1', 'o3', 'o4', 'qwen3-max', 'glm-z1']

function resolveAutoTokenLimit(model: string, thinkingMode: ThinkingMode, debateRounds: number): number {
  const rounds = Math.min(3, Math.max(1, debateRounds))
  const lower = model.trim().toLowerCase()
  const thinkingActive = thinkingMode === 'enabled'
    || (thinkingMode === 'auto' && REASONING_MODEL_MARKERS.some((marker) => lower.includes(marker)))
  if (thinkingActive) {
    return rounds === 1 ? 12288 : rounds === 2 ? 16384 : 24576
  }
  return rounds === 1 ? 6144 : rounds === 2 ? 8192 : 10240
}

function LlmConfigCard({ config, isCloudAdmin = false }: { config: RuntimeConfig; isCloudAdmin?: boolean }) {
  const queryClient = useQueryClient()
  const [messageApi, contextHolder] = message.useMessage()
  const [enabled, setEnabled] = useState(config.llm_enabled)
  const [baseUrl, setBaseUrl] = useState(config.llm_base_url)
  const [model, setModel] = useState(config.llm_model)
  const [apiKeyDraft, setApiKeyDraft] = useState('')
  const [timeoutSeconds, setTimeoutSeconds] = useState<number>(config.llm_timeout_seconds)
  const [thinkingMode, setThinkingMode] = useState<ThinkingMode>(config.llm_thinking_mode ?? 'auto')
  const [debateRounds, setDebateRounds] = useState<number>(config.llm_debate_rounds ?? 2)
  const [probeResult, setProbeResult] = useState<ConnectionTestResult | null>(null)
  const autoTokenLimit = resolveAutoTokenLimit(model, thinkingMode, debateRounds)

  const activePreset = config.presets.find(
    (preset) => preset.base_url && baseUrl.trim().replace(/\/+$/, '') === preset.base_url.replace(/\/+$/, ''),
  )

  const saveMutation = useMutation({
    mutationFn: updateRuntimeConfig,
    onSuccess: async (updated) => {
      queryClient.setQueryData(['runtime-config'], updated)
      setApiKeyDraft('')
      messageApi.success('大模型配置已保存并立即生效')
      await queryClient.invalidateQueries({ queryKey: ['runtime-config'] })
    },
    onError: () => {
      messageApi.error('保存失败：请检查 Base URL（需以 http:// 或 https:// 开头）与模型名称')
    },
  })

  const probeMutation = useMutation({
    mutationFn: testLlmConnection,
    onSuccess: (result) => {
      setProbeResult(result)
      if (result.ok) messageApi.success('大模型连接测试通过')
      else messageApi.warning(result.message)
    },
    onError: () => {
      setProbeResult({
        ok: false,
        target: 'llm',
        provider_url: baseUrl.trim(),
        model: model.trim(),
        latency_ms: 0,
        message: '连接测试请求失败，请检查本地后端服务与输入格式。',
        error_code: 'request_failed',
      })
    },
  })

  const applyPreset = (preset: LLMProviderPreset) => {
    setProbeResult(null)
    if (preset.base_url) setBaseUrl(preset.base_url)
    if (preset.default_model) setModel(preset.default_model)
  }

  const handleSave = () => {
    const cleanedUrl = baseUrl.trim()
    const cleanedModel = model.trim()
    if (!cleanedUrl.startsWith('http://') && !cleanedUrl.startsWith('https://')) {
      messageApi.warning('API Base URL 必须以 http:// 或 https:// 开头')
      return
    }
    if (!cleanedModel) {
      messageApi.warning('模型名称不能为空')
      return
    }
    saveMutation.mutate({
      llm_enabled: enabled,
      llm_base_url: cleanedUrl,
      llm_model: cleanedModel,
      llm_api_key: apiKeyDraft.trim() || undefined,
      llm_timeout_seconds: timeoutSeconds,
      llm_thinking_mode: thinkingMode,
      llm_debate_rounds: debateRounds,
    })
  }

  const handleTest = () => {
    setProbeResult(null)
    probeMutation.mutate({
      llm_base_url: baseUrl.trim() || undefined,
      llm_model: model.trim() || undefined,
      llm_api_key: apiKeyDraft.trim() || undefined,
      llm_timeout_seconds: timeoutSeconds,
    })
  }

  const handleClearKey = () => {
    setApiKeyDraft('')
    setProbeResult(null)
    saveMutation.mutate({ clear_llm_api_key: true })
  }

  return (
    <Card
      className="content-panel settings-config-card"
      title={
        <Space>
          <ApiOutlined />
          <span>{isCloudAdmin ? '云端平台大模型托管配置（全站共享）' : '大模型与 API Key 配置'}</span>
        </Space>
      }
      extra={
        <Space size={6}>
          <Tag color={config.llm_enabled ? 'green' : 'default'}>{config.llm_enabled ? '已启用' : '已关闭'}</Tag>
          <Tag className="numeric">自动额度 {autoTokenLimit.toLocaleString()} tok</Tag>
          {config.has_llm_api_key && config.llm_api_key_masked ? (
            <Tag color="blue" icon={<KeyOutlined />}>
              {config.llm_api_key_masked} · {sourceLabel(config.llm_api_key_source)}
            </Tag>
          ) : (
            <Tag color="warning">未配置 API Key</Tag>
          )}
        </Space>
      }
    >
      {contextHolder}
      <div className="settings-form-stack">
        {isCloudAdmin ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            在此保存的大模型服务配置与加密 API Key 将作为全站托管配置，供所有邀请注册用户在免费试用额度内直接调用；普通用户看不到具体模型与密钥。
          </Typography.Text>
        ) : null}
        <div className="settings-preset-bar">
          <Typography.Text type="secondary" className="settings-field-label">服务商预设</Typography.Text>
          <Space wrap size={8}>
            {config.presets.map((preset) => (
              <Button
                key={preset.id}
                size="small"
                type={activePreset?.id === preset.id ? 'primary' : 'default'}
                ghost={activePreset?.id === preset.id}
                onClick={() => applyPreset(preset)}
              >
                {preset.label}
              </Button>
            ))}
          </Space>
        </div>

        <div className="settings-switch-row">
          <label htmlFor="settings-llm-enabled" className="settings-field-label">启用大模型深度研究简报</label>
          <Switch id="settings-llm-enabled" checked={enabled} onChange={setEnabled} />
        </div>

        <div className="settings-grid-form">
          <div className="settings-col-6 settings-field">
            <label htmlFor="settings-llm-base-url" className="settings-field-label">API Base URL</label>
            <Input
              id="settings-llm-base-url"
              value={baseUrl}
              onChange={(event) => setBaseUrl(event.target.value)}
              placeholder="https://api.deepseek.com"
            />
          </div>

          <div className="settings-col-6 settings-field">
            <label htmlFor="settings-llm-model" className="settings-field-label">模型名称</label>
            <Input
              id="settings-llm-model"
              value={model}
              onChange={(event) => setModel(event.target.value)}
              placeholder="deepseek-flash"
            />
            {activePreset && activePreset.models.length > 0 ? (
              <Space wrap size={6} className="settings-model-chips">
                {activePreset.models.map((candidateModel) => (
                  <Tag
                    key={candidateModel}
                    color={model === candidateModel ? 'green' : 'default'}
                    className="settings-model-chip"
                    onClick={() => setModel(candidateModel)}
                  >
                    {candidateModel}
                  </Tag>
                ))}
              </Space>
            ) : null}
          </div>

          <div className="settings-col-6 settings-field">
            <label htmlFor="settings-llm-api-key" className="settings-field-label">API Key</label>
            <Input.Password
              id="settings-llm-api-key"
              value={apiKeyDraft}
              autoComplete="new-password"
              onChange={(event) => setApiKeyDraft(event.target.value)}
              placeholder={
                config.has_llm_api_key && config.llm_api_key_masked
                  ? `${config.llm_api_key_masked}（留空保持不变）`
                  : 'sk-...'
              }
            />
          </div>

          <div className="settings-col-6 settings-field">
            <label htmlFor="settings-llm-timeout" className="settings-field-label">超时（秒）</label>
            <InputNumber
              id="settings-llm-timeout"
              min={5}
              max={600}
              value={timeoutSeconds}
              onChange={(value) => { if (typeof value === 'number') setTimeoutSeconds(value) }}
              style={{ width: '100%' }}
            />
          </div>

          <div className="settings-col-6 settings-field">
            <span className="settings-field-label">推理模式（Thinking）</span>
            <Segmented
              block
              aria-label="推理模式"
              value={thinkingMode}
              onChange={(val) => setThinkingMode(val as ThinkingMode)}
              options={[
                { label: '自动适配', value: 'auto' },
                { label: '深度推理', value: 'enabled' },
                { label: '快速关闭', value: 'disabled' },
              ]}
            />
          </div>

          <div className="settings-col-6 settings-field">
            <span className="settings-field-label">多空辩论轮次</span>
            <Segmented
              block
              aria-label="多空辩论轮次"
              value={debateRounds}
              onChange={(val) => setDebateRounds(Number(val))}
              options={[
                { label: '1 轮 · 快速立论', value: 1 },
                { label: '2 轮 · 标准交锋', value: 2 },
                { label: '3 轮 · 深度辩论', value: 3 },
              ]}
            />
          </div>
        </div>

        {probeResult ? (
          <Alert
            type={probeResult.ok ? 'success' : 'error'}
            showIcon
            closable
            onClose={() => setProbeResult(null)}
            title={probeResult.message}
          />
        ) : null}

        <div className="settings-actions">
          <Space>
            <Button
              type="primary"
              icon={<CheckCircleOutlined aria-hidden="true" />}
              loading={saveMutation.isPending}
              onClick={handleSave}
            >
              保存大模型配置
            </Button>
            <Button
              icon={<ThunderboltOutlined aria-hidden="true" />}
              loading={probeMutation.isPending}
              onClick={handleTest}
            >
              测试大模型连接
            </Button>
            {config.has_llm_api_key ? (
              <Popconfirm
                title="清除当前生效的 API Key？"
                description="清除后需重新填写后才能生成简报。"
                okText="确认清除"
                cancelText="取消"
                onConfirm={handleClearKey}
              >
                <Button danger type="text" loading={saveMutation.isPending}>清除 API Key</Button>
              </Popconfirm>
            ) : null}
          </Space>
          {config.updated_at ? (
            <Typography.Text type="secondary" className="settings-field-hint numeric">
              {displayTime(config.updated_at)}
            </Typography.Text>
          ) : null}
        </div>
      </div>
    </Card>
  )
}

function CloudQuotaConfigCard({ config }: { config: RuntimeConfig }) {
  const queryClient = useQueryClient()
  const updateBriefQuota = useAuthStore((state) => state.updateBriefQuota)
  const [messageApi, contextHolder] = message.useMessage()
  const maxRounds = Math.min(2, Math.max(1, config.max_debate_rounds ?? 2))
  const initialRounds = Math.min(maxRounds, Math.max(1, config.llm_debate_rounds ?? 2))
  const [debateRounds, setDebateRounds] = useState<number>(initialRounds)
  const quota = config.brief_quota
  const remaining = quota?.remaining ?? 0
  const total = quota?.total ?? 5
  const used = quota?.used ?? 0
  const reserved = quota?.reserved ?? 0

  const saveMutation = useMutation({
    mutationFn: updateRuntimeConfig,
    onSuccess: async (updated) => {
      queryClient.setQueryData(['runtime-config'], updated)
      if (updated.brief_quota) updateBriefQuota(updated.brief_quota)
      messageApi.success('辩论深度偏好已保存')
      await queryClient.invalidateQueries({ queryKey: ['runtime-config'] })
    },
    onError: (error) => {
      messageApi.error(error instanceof ApiRequestError ? error.message : '保存辩论偏好失败，请稍后重试')
    },
  })

  return (
    <Card
      className="content-panel settings-config-card"
      title={<Space><CloudOutlined /><span>云端研究简报额度与辩论深度</span></Space>}
      extra={
        <Space size={6}>
          <Tag color={config.llm_enabled ? 'green' : 'warning'}>
            {config.llm_enabled ? '云端大模型已就绪' : '云端模型维护中'}
          </Tag>
          <Tag color="blue">2000 积分行情数据托管</Tag>
        </Space>
      }
    >
      {contextHolder}
      <div className="settings-form-stack">
        <div className="settings-stats-grid">
          <Card size="small">
            <Statistic
              title="剩余免费试用简报"
              value={remaining}
              suffix={`/ ${total} 次`}
              styles={{ content: { color: remaining > 0 ? '#8cf8b0' : '#f7b955' } }}
            />
          </Card>
          <Card size="small">
            <Statistic title="已成功生成" value={used} suffix="次" />
          </Card>
          <Card size="small">
            <Statistic title="进行中预扣" value={reserved} suffix="次" />
          </Card>
        </div>

        <Typography.Text type="secondary" style={{ fontSize: 12, lineHeight: 1.65 }}>
          云端版由平台统一提供大模型算力与 2000 积分档 A 股行情数据，无需填写 API Key 或 Tushare Token。提交简报时预扣 1 次额度，若生成失败或超时将自动退还；如需无限次数生成及导入导出自定义策略，可部署本地工作台配合自有凭证使用。
        </Typography.Text>

        {!config.llm_enabled ? (
          <Alert
            type="warning"
            showIcon
            title="云端大模型服务暂未开启，请联系维护者启用后再生成研究简报（不会扣减您的试用次数）。"
          />
        ) : null}

        <div className="settings-grid-form">
          <div className="settings-col-6 settings-field">
            <span className="settings-field-label">多空辩论深度（云端体验支持 1~2 轮）</span>
            <Segmented
              block
              aria-label="多空辩论轮次"
              value={debateRounds}
              onChange={(val) => setDebateRounds(Number(val))}
              options={[
                { label: '1 轮 · 快速立论', value: 1 },
                { label: '2 轮 · 标准交锋', value: 2 },
              ]}
            />
          </div>
        </div>

        <div className="settings-actions">
          <Button
            type="primary"
            icon={<CheckCircleOutlined aria-hidden="true" />}
            loading={saveMutation.isPending}
            disabled={debateRounds === initialRounds}
            onClick={() => saveMutation.mutate({ llm_debate_rounds: debateRounds })}
          >
            保存辩论偏好
          </Button>
          {remaining === 0 ? (
            <Tag color="warning">免费试用次数已用完，可联系维护者增加额度或本地部署</Tag>
          ) : null}
        </div>
      </div>
    </Card>
  )
}

function TushareConfigCard({ config, isCloudAdmin = false }: { config: RuntimeConfig; isCloudAdmin?: boolean }) {
  const queryClient = useQueryClient()
  const [messageApi, contextHolder] = message.useMessage()
  const [tokenDraft, setTokenDraft] = useState('')
  const [probeResult, setProbeResult] = useState<ConnectionTestResult | null>(null)

  const saveMutation = useMutation({
    mutationFn: updateRuntimeConfig,
    onSuccess: async (updated) => {
      queryClient.setQueryData(['runtime-config'], updated)
      setTokenDraft('')
      messageApi.success('Tushare Token 已保存并立即生效')
      await queryClient.invalidateQueries({ queryKey: ['runtime-config'] })
    },
    onError: () => {
      messageApi.error('保存 Tushare Token 失败，请稍后重试')
    },
  })

  const probeMutation = useMutation({
    mutationFn: testTushareConnection,
    onSuccess: (result) => {
      setProbeResult(result)
      if (result.ok) messageApi.success('Tushare 连接测试通过')
      else messageApi.warning(result.message)
    },
    onError: () => {
      setProbeResult({
        ok: false,
        target: 'tushare',
        provider_url: 'https://api.tushare.pro',
        model: null,
        latency_ms: 0,
        message: 'Tushare 测试请求失败，请稍后重试。',
        error_code: 'request_failed',
      })
    },
  })

  const handleSave = () => {
    const cleaned = tokenDraft.trim()
    if (!cleaned) {
      messageApi.info('未输入新 Token，当前配置保持不变')
      return
    }
    saveMutation.mutate({ tushare_token: cleaned })
  }

  const handleTest = () => {
    setProbeResult(null)
    probeMutation.mutate({ tushare_token: tokenDraft.trim() || undefined })
  }

  const handleClear = () => {
    setTokenDraft('')
    setProbeResult(null)
    saveMutation.mutate({ clear_tushare_token: true })
  }

  return (
    <Card
      className="content-panel settings-config-card"
      title={
        <Space>
          <DatabaseOutlined />
          <span>{isCloudAdmin ? '云端行情数据源凭证（Tushare Token · 全站共享）' : '行情数据源凭证（Tushare Token，可选）'}</span>
        </Space>
      }
      extra={
        config.has_tushare_token && config.tushare_token_masked ? (
          <Tag color="green" icon={<KeyOutlined />}>
            {config.tushare_token_masked} · {sourceLabel(config.tushare_token_source)}
          </Tag>
        ) : (
          <Tag color="default">免费数据源组合</Tag>
        )
      }
    >
      {contextHolder}
      <div className="settings-form-stack">
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {isCloudAdmin
            ? '在此配置项目维护者的 Tushare Pro Token（如 2000 积分档），全站用户共享该行情与财报缓存，普通用户不可查看或修改。'
            : '本地部署工作台使用您自己的行情凭证：未填写时自动回退免费数据源组合，填写自有 Tushare Pro Token 可获得更完整的全市场日线、估值与财务数据。'}
        </Typography.Text>
        <div className="settings-field">
          <label htmlFor="settings-tushare-token" className="settings-field-label">Tushare Token</label>
          <Input.Password
            id="settings-tushare-token"
            value={tokenDraft}
            autoComplete="new-password"
            onChange={(event) => setTokenDraft(event.target.value)}
            placeholder={
              config.has_tushare_token && config.tushare_token_masked
                ? `${config.tushare_token_masked}（留空保持不变）`
                : '可选：Tushare Pro Token'
            }
          />
        </div>

        {probeResult ? (
          <Alert
            type={probeResult.ok ? 'success' : 'error'}
            showIcon
            closable
            onClose={() => setProbeResult(null)}
            title={probeResult.message}
          />
        ) : null}

        <div className="settings-actions">
          <Space>
            <Button
              type="primary"
              icon={<CheckCircleOutlined aria-hidden="true" />}
              loading={saveMutation.isPending}
              onClick={handleSave}
            >
              保存数据源配置
            </Button>
            <Button
              icon={<ThunderboltOutlined aria-hidden="true" />}
              loading={probeMutation.isPending}
              onClick={handleTest}
            >
              测试 Tushare 连接
            </Button>
            {config.has_tushare_token ? (
              <Popconfirm
                title="清除当前生效的 Tushare Token？"
                description="清除后将回退至免费数据源组合。"
                okText="确认清除"
                cancelText="取消"
                onConfirm={handleClear}
              >
                <Button danger type="text" loading={saveMutation.isPending}>清除 Token</Button>
              </Popconfirm>
            ) : null}
          </Space>
        </div>
      </div>
    </Card>
  )
}

export function SettingsPage() {
  const authRequired = useAuthStore((state) => state.authRequired)
  const user = useAuthStore((state) => state.user)
  const updateBriefQuota = useAuthStore((state) => state.updateBriefQuota)
  const isAdmin = !authRequired || user?.role === 'admin'
  const isCloudAdmin = authRequired && user?.role === 'admin'
  const isCloudRegularUser = authRequired && user?.role !== 'admin'

  const health = useQuery({ queryKey: ['health'], queryFn: ({ signal }) => dataAdapter.getHealth(signal), staleTime: 30_000 })
  const latestScan = useQuery({
    queryKey: ['latest-scan'],
    queryFn: ({ signal }) => dataAdapter.getLatestScan(signal),
    staleTime: 30_000,
    enabled: isAdmin,
  })
  const runtimeConfig = useQuery({
    queryKey: ['runtime-config'],
    queryFn: ({ signal }) => getRuntimeConfig(signal),
    staleTime: 30_000,
    retry: false,
  })
  const agentStrategies = useQuery({
    queryKey: ['agent-strategies'],
    queryFn: ({ signal }) => getAgentStrategies(signal),
    staleTime: 30_000,
    retry: false,
  })
  const scoringStrategies = useQuery({
    queryKey: ['scoring-strategies'],
    queryFn: ({ signal }) => getScoringStrategies(signal),
    staleTime: 30_000,
    retry: false,
  })

  useEffect(() => {
    if (runtimeConfig.data?.brief_quota) {
      updateBriefQuota(runtimeConfig.data.brief_quota)
    }
  }, [runtimeConfig.data?.brief_quota, updateBriefQuota])

  if (health.isLoading || (isAdmin && latestScan.isLoading)) {
    return <AppShell title="系统设置"><DataState title="正在读取系统状态" detail="加载中…" /></AppShell>
  }
  if (health.isError || (isAdmin && latestScan.isError) || !health.data) {
    return <AppShell title="系统设置"><DataState tone="error" title="系统状态暂时无法加载" detail="请稍后重试。" /></AppShell>
  }
  const scan = latestScan.data?.latest_scheduled_scan
  const configKey = runtimeConfig.data
    ? `${runtimeConfig.data.updated_at ?? 'init'}-${runtimeConfig.data.llm_model}-${runtimeConfig.data.llm_thinking_mode ?? 'auto'}-${runtimeConfig.data.llm_debate_rounds ?? 2}-${runtimeConfig.data.llm_api_key_masked ?? 'none'}-${runtimeConfig.data.tushare_token_masked ?? 'none'}`
    : 'loading'
  const canManageCredentials = runtimeConfig.data?.can_manage_credentials ?? isAdmin
  const canCustomizeStrategies = runtimeConfig.data?.can_customize_strategies ?? isAdmin

  return (
    <AppShell title="系统设置">
      <section className="settings-page">
        {!authRequired ? (
          <Alert
            type="info"
            showIcon
            title="本地部署工作台 · 自有凭证模式"
            description="支持像管理员一样自由导入/导出评分策略与 Agent 预设、微调 6 角色提示词，且不限研究简报生成次数；请使用您自己的大模型 API Key 与（推荐）Tushare Token。"
          />
        ) : null}

        {runtimeConfig.data ? (
          <>
            {canManageCredentials && !isCloudRegularUser ? (
              <LlmConfigCard key={`llm-${configKey}`} config={runtimeConfig.data} isCloudAdmin={isCloudAdmin} />
            ) : (
              <CloudQuotaConfigCard key={`cloud-quota-${configKey}`} config={runtimeConfig.data} />
            )}
            {agentStrategies.data ? (
              <AgentStrategyCard
                key={`agents-${agentStrategies.data.active_pack_id}-${agentStrategies.data.active_version_tag}`}
                data={agentStrategies.data}
                canCustomize={canCustomizeStrategies && (agentStrategies.data.can_customize ?? true)}
                canExport={canCustomizeStrategies && (agentStrategies.data.can_export ?? true)}
              />
            ) : null}
            {scoringStrategies.data ? (
              <ScoringStrategyCard
                key={`scoring-${scoringStrategies.data.active_strategy_id}-${scoringStrategies.data.active_fingerprint}`}
                data={scoringStrategies.data}
                canMutate={canCustomizeStrategies && (scoringStrategies.data.can_customize ?? true)}
                canExport={canCustomizeStrategies && (scoringStrategies.data.can_export ?? true)}
              />
            ) : null}
            {isAdmin && canManageCredentials ? (
              <TushareConfigCard key={`ts-${configKey}`} config={runtimeConfig.data} isCloudAdmin={isCloudAdmin} />
            ) : null}
            {isCloudAdmin ? (
              <>
                <InviteCodesCard />
                <UserQuotasCard />
              </>
            ) : null}
          </>
        ) : runtimeConfig.isError ? (
          <Alert
            type="warning"
            showIcon
            title="暂时无法读取运行时配置接口，请确认后端服务已启动。"
          />
        ) : null}

        {isAdmin ? (
          <>
            <div className="settings-stats-grid">
              <Card>
                <Statistic title="SQLite 缓存" value={health.data.daily_bar_count} suffix="条日线" />
                <Typography.Text type="secondary" className="numeric">{health.data.state}</Typography.Text>
              </Card>
              <Card>
                <Statistic title="缓存最新时间" value={displayTime(health.data.latest_cache_at)} styles={{ content: { fontSize: 18 } }} />
              </Card>
              <Card>
                <Typography.Text type="secondary">运维台账</Typography.Text>
                <Typography.Title level={4} style={{ marginTop: 6, marginBottom: 10 }}>全市场预热与任务</Typography.Title>
                <Space size={8}>
                  <Tag color="green">{runtimeConfig.data?.has_tushare_token ? 'Tushare 已配置' : '免费组合'}</Tag>
                  <Link to="/operations">打开运维台账 →</Link>
                </Space>
              </Card>
            </div>

            <Card className="content-panel" title="运行状态">
              <Descriptions
                column={2}
                size="small"
                items={[
                  { key: 'schema', label: 'SQLite Schema', children: health.data.schema_ready ? '已就绪' : '未就绪' },
                  { key: 'version', label: '应用版本', children: health.data.app_version },
                  { key: 'scan', label: '定时扫描', children: scan ? '已有记录' : '尚无记录' },
                  {
                    key: 'secrets',
                    label: '凭证存储',
                    children: authRequired
                      ? 'AES-256-GCM 平台托管加密存储（全站统一管理，普通用户不可见）'
                      : '本地 SQLite（自有凭证，接口仅返回脱敏掩码）',
                  },
                ]}
              />
            </Card>
          </>
        ) : null}
      </section>
    </AppShell>
  )
}
