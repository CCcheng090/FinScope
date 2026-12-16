import { useState } from 'react'
import { CheckCircleOutlined, DiffOutlined, DownloadOutlined, SlidersOutlined, UploadOutlined } from '@ant-design/icons'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Input, Modal, Space, Statistic, Table, Tag, Typography, message } from 'antd'

import {
  activateScoringStrategy,
  importScoringStrategy,
  previewScoringShadowDiff,
} from '../../api/operations'
import type { ScoringStrategies, ScoringStrategy, ShadowDiffMover, ShadowDiffResult } from '../../types/api'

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

export function ScoringStrategyCard({ data, canMutate = true }: { data: ScoringStrategies; canMutate?: boolean }) {
  const queryClient = useQueryClient()
  const [messageApi, contextHolder] = message.useMessage()
  const [selectedId, setSelectedId] = useState(data.active_strategy_id)
  const [diffResult, setDiffResult] = useState<ShadowDiffResult | null>(null)
  const [importOpen, setImportOpen] = useState(false)
  const [importJson, setImportJson] = useState('')

  const selected = data.strategies.find((s) => s.strategy_id === selectedId) ?? data.strategies[0]

  const diffMutation = useMutation({
    mutationFn: previewScoringShadowDiff,
    onSuccess: (result) => {
      setDiffResult(result)
      messageApi.success(`影子对比完成（覆盖 ${result.total_evaluated} 只本地缓存股，未改动线上评分）`)
    },
    onError: () => {
      messageApi.error('影子对比失败，请检查策略配置')
    },
  })

  const activateMutation = useMutation({
    mutationFn: activateScoringStrategy,
    onSuccess: async (updated) => {
      queryClient.setQueryData(['scoring-strategies'], updated)
      setSelectedId(updated.active_strategy_id)
      const countText = typeof updated.recomputed_count === 'number'
        ? `（本地重算 ${updated.recomputed_count} 只缓存股）`
        : ''
      messageApi.success(`评分策略已升级生效${countText}`)
      await queryClient.invalidateQueries({ queryKey: ['scoring-strategies'] })
      await queryClient.invalidateQueries({ queryKey: ['screener'] })
    },
    onError: () => {
      messageApi.error('激活策略失败，请稍后重试')
    },
  })

  const importMutation = useMutation({
    mutationFn: importScoringStrategy,
    onSuccess: async (updated) => {
      queryClient.setQueryData(['scoring-strategies'], updated)
      setImportOpen(false)
      setImportJson('')
      messageApi.success('新评分策略包已导入，可先点击「影子对比预览」验收')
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
      title={<Space><SlidersOutlined /><span>确定性评分策略引擎（可版本化升级）</span></Space>}
      extra={
        <Space size={6}>
          <Tag color="green">{data.active_policy_version}</Tag>
          <Tag className="numeric">{data.active_fingerprint}</Tag>
        </Space>
      }
    >
      {contextHolder}
      <div className="settings-form-stack">
        <div className="strategy-pack-grid">
          {data.strategies.map((strategy) => {
            const active = strategy.strategy_id === selectedId
            const isLive = strategy.strategy_id === data.active_strategy_id
            return (
              <button
                key={strategy.strategy_id}
                type="button"
                className={`strategy-pack-tile${active ? ' is-active' : ''}`}
                onClick={() => {
                  setSelectedId(strategy.strategy_id)
                  setDiffResult(null)
                }}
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
              icon={<DiffOutlined aria-hidden="true" />}
              loading={diffMutation.isPending}
              disabled={!selected}
              onClick={() => {
                if (selected) diffMutation.mutate({ candidate_strategy_id: selected.strategy_id })
              }}
            >
              影子对比预览（不改线上）
            </Button>
            {canMutate ? (
              <Button
                type="primary"
                icon={<CheckCircleOutlined aria-hidden="true" />}
                loading={activateMutation.isPending}
                disabled={!selected || selected.strategy_id === data.active_strategy_id}
                onClick={() => {
                  if (selected) activateMutation.mutate(selected.strategy_id)
                }}
              >
                激活策略并重算全市场
              </Button>
            ) : null}
            {selected ? (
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

        {diffResult ? (
          <Card
            size="small"
            title={`影子对比：${diffResult.baseline_display_name} → ${diffResult.candidate_display_name}`}
            extra={<Tag color="blue" className="numeric">样本 {diffResult.total_evaluated} 只 · Top30 重合 {diffResult.top30_overlap_count}/30</Tag>}
          >
            <div className="shadow-diff-summary" style={{ marginBottom: 12 }}>
              <Statistic title="基线均分" value={diffResult.score_stats.baseline_mean ?? 0} precision={2} />
              <Statistic title="候选均分" value={diffResult.score_stats.candidate_mean ?? 0} precision={2} />
              <Statistic title="均分变化" value={diffResult.score_stats.mean_delta ?? 0} precision={2} />
              <Statistic title="最大变动幅度" value={diffResult.score_stats.max_up_delta ?? 0} precision={2} prefix="+" />
            </div>

            <Space wrap size={8} style={{ marginBottom: 12 }}>
              {diffResult.rating_distribution.map((item) => (
                <Tag key={item.rating} className="numeric">
                  {item.rating}：{item.baseline_count} → {item.candidate_count}（{item.delta >= 0 ? `+${item.delta}` : item.delta}）
                </Tag>
              ))}
            </Space>

            {diffResult.biggest_movers.length > 0 ? (
              <Table<ShadowDiffMover>
                rowKey="ts_code"
                size="small"
                pagination={false}
                dataSource={diffResult.biggest_movers}
                columns={[
                  { title: '标的', dataIndex: 'name', render: (name: string, row) => `${name} (${row.ts_code})` },
                  { title: '基线分', dataIndex: 'baseline_score', className: 'numeric' },
                  { title: '候选分', dataIndex: 'candidate_score', className: 'numeric' },
                  {
                    title: '分差',
                    dataIndex: 'score_delta',
                    className: 'numeric',
                    render: (v: number) => (
                      <Tag color={v > 0 ? 'red' : v < 0 ? 'green' : 'default'}>
                        {v > 0 ? `+${v.toFixed(2)}` : v.toFixed(2)}
                      </Tag>
                    ),
                  },
                  { title: '评级变化', render: (_, row) => `${row.baseline_rating} → ${row.candidate_rating}` },
                  { title: '排名变化', render: (_, row) => `#${row.baseline_rank} → #${row.candidate_rank}` },
                ]}
              />
            ) : null}
          </Card>
        ) : null}
      </div>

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
    </Card>
  )
}
