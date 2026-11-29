import { Drawer, Empty, Space, Tag, Typography } from 'antd'
import type { Source } from '../../types/api'
import { formatDate } from '../../features/research/format'

interface EvidenceDrawerProps {
  open: boolean
  onClose: () => void
  sources: Source[]
  missingSourceIds: string[]
  sourceStatusByDomain: Record<string, string>
}

export function EvidenceDrawer({ open, onClose, sources, missingSourceIds, sourceStatusByDomain }: EvidenceDrawerProps) {
  return <Drawer title="证据来源与引用关系" placement="right" size="large" open={open} onClose={onClose}>
    {missingSourceIds.length > 0 ? <Typography.Paragraph type="warning">来源快照不完整：{missingSourceIds.join('、')}。缺失不代表来源不存在或风险不存在。</Typography.Paragraph> : null}
    {sources.length === 0 ? <Empty description="来源不可用或未保存；不能据此推定没有相关来源。" /> : <Space orientation="vertical" size="middle" style={{ width: '100%' }}>{sources.map((source) => <article key={source.source_id} className="evidence-drawer__item"><Typography.Text strong><Tag color="geekblue">{source.source_id}</Tag>{source.title}</Typography.Text><div>{source.source_type} · {formatDate(source.published_at)} · 状态：{sourceStatusByDomain[source.source_type] ?? '未覆盖/数据不足'}</div><div>{source.excerpt}</div></article>)}</Space>}
  </Drawer>
}
