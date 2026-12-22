import { useState } from 'react'
import { CheckCircleOutlined, DownloadOutlined, ExperimentOutlined, ReloadOutlined, UploadOutlined } from '@ant-design/icons'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Collapse, Input, Modal, Popconfirm, Space, Tag, Typography, message } from 'antd'

import { activateAgentStrategy, importAgentStrategy, resetAgentStrategy } from '../../api/operations'
import type { AgentRoleOverride, AgentStrategies, AgentStrategyPack } from '../../types/api'

const ROLE_ORDER = [
  'technical_analyst',
  'fundamental_analyst',
  'news_event_analyst',
  'bull_researcher',
  'bear_researcher',
  'research_manager',
] as const

function downloadStrategyJson(pack: AgentStrategyPack) {
  const cleanPack = {
    pack_id: pack.pack_id,
    version: pack.version,
    display_name: pack.display_name,
    description: pack.description,
    changelog: pack.changelog,
    recommended_debate_rounds: pack.recommended_debate_rounds,
    roles: pack.roles,
  }
  const blob = new Blob([JSON.stringify(cleanPack, null, 2)], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `finscope-agent-strategy-${pack.pack_id}-${pack.version}.json`
  anchor.click()
  URL.revokeObjectURL(url)
}

export function AgentStrategyCard({
  data,
  canCustomize: canCustomizeProp,
  canExport: canExportProp,
}: {
  data: AgentStrategies
  canCustomize?: boolean
  canExport?: boolean
}) {
  const canCustomize = canCustomizeProp ?? data.can_customize ?? true
  const canExport = canExportProp ?? data.can_export ?? canCustomize
  const otaManaged = data.ota_managed ?? !canCustomize
  const queryClient = useQueryClient()
  const [messageApi, contextHolder] = message.useMessage()
  const [selectedPackId, setSelectedPackId] = useState(data.active_pack_id)
  const [roleDrafts, setRoleDrafts] = useState<Record<string, AgentRoleOverride>>(() => {
    const initial: Record<string, AgentRoleOverride> = {}
    for (const role of ROLE_ORDER) {
      initial[role] = {
        custom_note: data.role_overrides[role]?.custom_note ?? '',
        optional_model_override: data.role_overrides[role]?.optional_model_override ?? '',
      }
    }
    return initial
  })
  const [importOpen, setImportOpen] = useState(false)
  const [importJson, setImportJson] = useState('')

  const visiblePacks = canCustomize ? data.packs : data.packs.filter((p) => p.builtin)
  const selectedPack = visiblePacks.find((p) => p.pack_id === selectedPackId) ?? visiblePacks[0]

  const saveMutation = useMutation({
    mutationFn: activateAgentStrategy,
    onSuccess: async (updated) => {
      queryClient.setQueryData(['agent-strategies'], updated)
      messageApi.success(canCustomize ? 'Agent 预设策略已保存并生效' : 'Agent 分析风格已切换生效')
      await queryClient.invalidateQueries({ queryKey: ['agent-strategies'] })
      await queryClient.invalidateQueries({ queryKey: ['runtime-config'] })
    },
    onError: () => {
      messageApi.error(
        canCustomize
          ? '保存失败：请检查自定义要点是否触发风控护栏（禁止买卖指令或绕过边界）'
          : '切换分析风格失败，请稍后重试',
      )
    },
  })

  const importMutation = useMutation({
    mutationFn: importAgentStrategy,
    onSuccess: async (updated) => {
      queryClient.setQueryData(['agent-strategies'], updated)
      setSelectedPackId(updated.active_pack_id)
      setImportOpen(false)
      setImportJson('')
      messageApi.success('外部 Agent 策略包已导入并激活')
      await queryClient.invalidateQueries({ queryKey: ['agent-strategies'] })
    },
    onError: () => {
      messageApi.error('导入失败：JSON 格式不合法、pack_id 与内置冲突或触发安全护栏')
    },
  })

  const resetMutation = useMutation({
    mutationFn: resetAgentStrategy,
    onSuccess: async (updated) => {
      queryClient.setQueryData(['agent-strategies'], updated)
      setSelectedPackId(updated.active_pack_id)
      messageApi.success('已恢复仓库内置默认 Agent 策略')
      await queryClient.invalidateQueries({ queryKey: ['agent-strategies'] })
    },
  })

  const handleSave = () => {
    if (!canCustomize) {
      saveMutation.mutate({ pack_id: selectedPackId })
      return
    }
    const overrides: Record<string, AgentRoleOverride> = {}
    for (const role of ROLE_ORDER) {
      const draft = roleDrafts[role]
      const note = draft?.custom_note?.trim() ?? ''
      const modelOverride = draft?.optional_model_override?.trim() ?? ''
      if (note || modelOverride) {
        overrides[role] = {
          custom_note: note,
          optional_model_override: modelOverride || null,
        }
      }
    }
    saveMutation.mutate({ pack_id: selectedPackId, role_overrides: overrides })
  }

  const handleImport = () => {
    try {
      const parsed = JSON.parse(importJson) as Record<string, unknown>
      importMutation.mutate({ pack: parsed, activate: true })
    } catch {
      messageApi.warning('请输入有效的 JSON 策略包内容')
    }
  }

  return (
    <Card
      className="content-panel settings-config-card"
      title={
        <Space>
          <ExperimentOutlined />
          <span>{canCustomize ? 'Agent 预设策略与角色配置' : 'Agent 分析风格预设'}</span>
        </Space>
      }
      extra={
        <Space size={6}>
          {otaManaged ? (
            <Tag color="blue">云端 OTA 统一维护</Tag>
          ) : (
            <Tag color="green">独立于 API Key · 换人自动沿用</Tag>
          )}
          <Tag className="numeric">{data.active_version_tag}</Tag>
        </Space>
      }
    >
      {contextHolder}
      <div className="settings-form-stack">
        {otaManaged ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            云端内置分析风格由项目维护者通过 OTA 持续迭代升级，可在以下内置风格间自由切换；如需导入自定义预设或微调 6 角色提示词，请使用本地部署工作台。
          </Typography.Text>
        ) : null}

        <div className="strategy-pack-grid">
          {visiblePacks.map((pack) => {
            const active = pack.pack_id === selectedPackId
            return (
              <button
                key={pack.pack_id}
                type="button"
                className={`strategy-pack-tile${active ? ' is-active' : ''}`}
                onClick={() => setSelectedPackId(pack.pack_id)}
              >
                <Space style={{ justifyContent: 'space-between', width: '100%' }}>
                  <Typography.Text strong>{pack.display_name}</Typography.Text>
                  <Tag color={pack.builtin ? 'blue' : 'purple'}>{pack.builtin ? `内置 v${pack.version}` : '自定义'}</Tag>
                </Space>
                <Typography.Text type="secondary" style={{ fontSize: 12, lineHeight: 1.55 }}>
                  {pack.description}
                </Typography.Text>
              </button>
            )
          })}
        </div>

        {canCustomize && selectedPack ? (
          <Collapse
            size="small"
            items={[
              {
                key: 'roles',
                label: `展开 6 个 Agent 预设方法论与可选角色微调（${selectedPack.display_name}）`,
                children: (
                  <div className="strategy-roles-grid">
                    {ROLE_ORDER.map((roleKey) => {
                      const spec = selectedPack.roles[roleKey]
                      const draft = roleDrafts[roleKey] ?? { custom_note: '', optional_model_override: '' }
                      if (!spec) return null
                      return (
                        <div key={roleKey} className="strategy-role-card">
                          <Space style={{ justifyContent: 'space-between', width: '100%' }}>
                            <Typography.Text strong>{data.role_labels[roleKey] ?? roleKey}</Typography.Text>
                            <Tag>{spec.persona_title}</Tag>
                          </Space>
                          <Typography.Text type="secondary" style={{ fontSize: 12, lineHeight: 1.55 }}>
                            {spec.methodology}
                          </Typography.Text>
                          <div className="settings-field">
                            <span className="settings-field-hint">角色专属模型（可选，留空继承全局模型）</span>
                            <Input
                              size="small"
                              aria-label={`${data.role_labels[roleKey] ?? roleKey} 模型覆写`}
                              value={draft.optional_model_override ?? ''}
                              onChange={(event) => setRoleDrafts((prev) => ({
                                ...prev,
                                [roleKey]: { ...draft, optional_model_override: event.target.value },
                              }))}
                              placeholder="留空继承全局模型（例如 deepseek-v4-pro）"
                            />
                          </div>
                          <div className="settings-field">
                            <span className="settings-field-hint">本地补充偏好（可选，不含交易建议）</span>
                            <Input.TextArea
                              size="small"
                              autoSize={{ minRows: 1, maxRows: 3 }}
                              aria-label={`${data.role_labels[roleKey] ?? roleKey} 补充偏好`}
                              value={draft.custom_note}
                              onChange={(event) => setRoleDrafts((prev) => ({
                                ...prev,
                                [roleKey]: { ...draft, custom_note: event.target.value },
                              }))}
                              placeholder="例如：优先关注近 20 日量价配合与现金流匹配度"
                            />
                          </div>
                        </div>
                      )
                    })}
                  </div>
                ),
              },
            ]}
          />
        ) : null}

        <div className="settings-actions">
          <Space wrap>
            <Button
              type="primary"
              icon={<CheckCircleOutlined aria-hidden="true" />}
              loading={saveMutation.isPending}
              disabled={!selectedPack}
              onClick={handleSave}
            >
              {canCustomize ? '保存 Agent 策略' : '切换为此分析风格'}
            </Button>
            {canExport && selectedPack ? (
              <Button
                icon={<DownloadOutlined aria-hidden="true" />}
                onClick={() => downloadStrategyJson(selectedPack)}
              >
                导出策略包 JSON
              </Button>
            ) : null}
            {canCustomize ? (
              <>
                <Button
                  icon={<UploadOutlined aria-hidden="true" />}
                  onClick={() => setImportOpen(true)}
                >
                  导入策略包 JSON
                </Button>
                <Popconfirm
                  title="恢复仓库内置默认 Agent 策略？"
                  description="将切回机构均衡研报派并清空本地角色微调。"
                  okText="确认恢复"
                  cancelText="取消"
                  onConfirm={() => resetMutation.mutate()}
                >
                  <Button type="text" icon={<ReloadOutlined aria-hidden="true" />} loading={resetMutation.isPending}>
                    恢复默认
                  </Button>
                </Popconfirm>
              </>
            ) : null}
          </Space>
        </div>
      </div>

      {canCustomize ? (
        <Modal
          open={importOpen}
          title="导入 Agent 预设策略包（JSON）"
          okText="校验并导入"
          cancelText="取消"
          confirmLoading={importMutation.isPending}
          onOk={handleImport}
          onCancel={() => setImportOpen(false)}
        >
          <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
            请粘贴导出的 FinScope Agent 策略包 JSON（需使用与内置包不同的 pack_id；导入时自动执行风控护栏校验，不含任何 API Key）。
          </Typography.Paragraph>
          <Input.TextArea
            rows={10}
            value={importJson}
            onChange={(event) => setImportJson(event.target.value)}
            placeholder='{"pack_id": "my_custom_v1", "version": "1.0.0", ...}'
          />
        </Modal>
      ) : null}
    </Card>
  )
}
