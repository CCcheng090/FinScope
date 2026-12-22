import { useState } from 'react'
import { CheckCircleOutlined, DownloadOutlined, SlidersOutlined, UploadOutlined } from '@ant-design/icons'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Input, Modal, Space, Tag, Typography, message } from 'antd'

import {
  activateScoringStrategy,
  importScoringStrategy,
} from '../../api/operations'
import type { ScoringStrategies, ScoringStrategy } from '../../types/api'

function downloadScoringJson(strategy: ScoringStrategy) {
  const clean = {
    strategy_id: strategy.strategy_id,
    version: strategy.version,
    policy_version: strategy.policy_version,
    display_name: strategy.display_name,
    description: strategy.description,
    changelog: strategy.changelog,
    style: strategy.style,
    factors: strategy.factors,
    event_modifier: strategy.event_modifier,
    neutral_anchor: strategy.neutral_anchor,
    rating_thresholds: strategy.rating_thresholds,
    coverage_caps: strategy.coverage_caps,
    deep_research_threshold: strategy.deep_research_threshold,
    risk_penalty_max: strategy.risk_penalty_max,
    hard_risk_policy_version: strategy.hard_risk_policy_version,
  }
  const blob = new Blob([JSON.stringify(clean, null, 2)], { type: 'application/json;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `finscope-scoring-strategy-${strategy.strategy_id}-${strategy.version}.json`
  anchor.click()
  URL.revokeObjectURL(url)
}

export function ScoringStrategyCard({
  data,
  canMutate: canMutateProp,
  canExport: canExportProp,
}: {
  data: ScoringStrategies
  canMutate?: boolean
  canExport?: boolean
}) {
  const canMutate = canMutateProp ?? data.can_customize ?? true
  const canExport = canExportProp ?? data.can_export ?? canMutate
  const otaManaged = data.ota_managed ?? !canMutate
  const queryClient = useQueryClient()
  const [messageApi, contextHolder] = message.useMessage()
  const [selectedId, setSelectedId] = useState(data.active_strategy_id)
  const [importOpen, setImportOpen] = useState(false)
  const [importJson, setImportJson] = useState('')

  const visibleStrategies = canMutate ? data.strategies : data.strategies.filter((s) => s.builtin)
  const selected = visibleStrategies.find((s) => s.strategy_id === selectedId) ?? visibleStrategies[0]
  const canActivateSelected = Boolean(selected && (selected.builtin || canMutate))

  const activateMutation = useMutation({
    mutationFn: activateScoringStrategy,
    onSuccess: async (updated) => {
      queryClient.setQueryData(['scoring-strategies'], updated)
      setSelectedId(updated.active_strategy_id)
      const activeSpec = updated.strategies.find((s) => s.strategy_id === updated.active_strategy_id)
      messageApi.success(activeSpec ? `已切换为「${activeSpec.display_name}」` : '评分策略已切换生效')
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['scoring-strategies'] }),
        queryClient.invalidateQueries({ queryKey: ['screener'] }),
        queryClient.invalidateQueries({ queryKey: ['runtime-config'] }),
      ])
    },
    onError: () => {
      messageApi.error('切换策略失败，请稍后重试')
    },
  })

  const importMutation = useMutation({
    mutationFn: importScoringStrategy,
    onSuccess: async (updated) => {
      queryClient.setQueryData(['scoring-strategies'], updated)
      setImportOpen(false)
      setImportJson('')
      messageApi.success('新评分策略包已导入')
      await queryClient.invalidateQueries({ queryKey: ['scoring-strategies'] })
    },
    onError: () => {
      messageApi.error('导入失败：权重之和必须为 100、calculator_id 必须已注册且 strategy_id 不与内置冲突')
    },
  })

  const handleImport = () => {
    try {
      const parsed = JSON.parse(importJson) as Record<string, unknown>
      importMutation.mutate({ strategy: parsed, activate: false })
    } catch {
      messageApi.warning('请输入有效的 JSON 策略规格')
    }
  }

  return (
    <Card
      className="content-panel settings-config-card"
      title={<Space><SlidersOutlined /><span>确定性评分策略</span></Space>}
      extra={
        <Space size={6}>
          {otaManaged ? <Tag color="blue">云端 OTA 统一维护</Tag> : null}
          <Tag color="green">{data.active_policy_version}</Tag>
          <Tag className="numeric">{data.active_fingerprint}</Tag>
        </Space>
      }
    >
      {contextHolder}
      <div className="settings-form-stack">
        {otaManaged ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            云端内置评分策略由维护者统一回测并 OTA 更新，不支持导入或导出策略配方；如需定制因子权重与阈值，请使用本地部署工作台。
          </Typography.Text>
        ) : null}

        <div className="strategy-pack-grid">
          {visibleStrategies.map((strategy) => {
            const active = strategy.strategy_id === selectedId
            const isLive = strategy.strategy_id === data.active_strategy_id
            return (
              <button
                key={strategy.strategy_id}
                type="button"
                className={`strategy-pack-tile${active ? ' is-active' : ''}`}
                onClick={() => setSelectedId(strategy.strategy_id)}
              >
                <Space style={{ justifyContent: 'space-between', width: '100%' }}>
                  <Typography.Text strong>{strategy.display_name}</Typography.Text>
                  <Space size={4}>
                    {isLive ? <Tag color="green">当前生效</Tag> : null}
                    <Tag color={strategy.builtin ? 'blue' : 'purple'}>v{strategy.version}</Tag>
                  </Space>
                </Space>
                <Typography.Text type="secondary" style={{ fontSize: 12, lineHeight: 1.55 }}>
                  {strategy.description}
                </Typography.Text>
                <Space wrap size={6}>
                  <Tag className="numeric">技术 {strategy.weights.technical ?? 0}%</Tag>
                  <Tag className="numeric">基本面 {strategy.weights.fundamental ?? 0}%</Tag>
                  <Tag className="numeric">估值 {strategy.weights.valuation ?? 0}%</Tag>
                  {(strategy.weights.liquidity_position ?? 0) > 0 ? (
                    <Tag color="cyan" className="numeric">量位防线 {strategy.weights.liquidity_position}%</Tag>
                  ) : null}
                  {(strategy.weights.risk_lowvol ?? 0) > 0 ? (
                    <Tag color="geekblue" className="numeric">低波回撤 {strategy.weights.risk_lowvol}%</Tag>
                  ) : null}
                </Space>
              </button>
            )
          })}
        </div>

        <div className="settings-actions">
          <Space wrap>
            <Button
              type="primary"
              icon={<CheckCircleOutlined aria-hidden="true" />}
              loading={activateMutation.isPending}
              disabled={!canActivateSelected || !selected || selected.strategy_id === data.active_strategy_id}
              onClick={() => {
                if (selected) activateMutation.mutate(selected.strategy_id)
              }}
            >
              切换为此策略
            </Button>
            {canExport && selected ? (
              <Button
                icon={<DownloadOutlined aria-hidden="true" />}
                onClick={() => downloadScoringJson(selected)}
              >
                导出策略 JSON
              </Button>
            ) : null}
            {canMutate ? (
              <Button
                icon={<UploadOutlined aria-hidden="true" />}
                onClick={() => setImportOpen(true)}
              >
                导入新策略 JSON
              </Button>
            ) : null}
          </Space>
        </div>
      </div>

      {canMutate ? (
        <Modal
          open={importOpen}
          title="导入确定性评分策略包（JSON）"
          okText="校验并导入"
          cancelText="取消"
          confirmLoading={importMutation.isPending}
          onOk={handleImport}
          onCancel={() => setImportOpen(false)}
        >
          <Typography.Paragraph type="secondary" style={{ fontSize: 12 }}>
            可基于导出的策略 JSON 修改权重、因子参数或阈值并指定新的 strategy_id 导入；硬风险熔断与低覆盖率降档红线不可绕过。
          </Typography.Paragraph>
          <Input.TextArea
            rows={10}
            value={importJson}
            onChange={(event) => setImportJson(event.target.value)}
            placeholder='{"strategy_id": "v4_my_strategy", "version": "4.0.0", ...}'
          />
        </Modal>
      ) : null}
    </Card>
  )
}
