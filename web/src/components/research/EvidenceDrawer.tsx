import { Descriptions, Divider, Drawer, Empty, Space, Tag, Typography } from 'antd'
import type { Source } from '../../types/api'
import { formatDate } from '../../features/research/format'

export interface WorkbenchAuditMeta {
  latestDataAt?: string | null
  provenanceLabel?: string
  cacheLabel?: string
  sourceSummary?: string
  riskState?: string
  qualifiedRisk?: string | null
  riskPenalty?: string
  softRiskCoverage?: string
  gaps?: string[]
}

interface EvidenceDrawerProps {
  open: boolean
  onClose: () => void
  sources: Source[]
  missingSourceIds: string[]
  sourceStatusByDomain: Record<string, string>
  auditMeta?: WorkbenchAuditMeta
}

export function EvidenceDrawer({
  open,
  onClose,
  sources,
  missingSourceIds,
  sourceStatusByDomain,
  auditMeta,
}: EvidenceDrawerProps) {
  return (
    <Drawer title="证据来源与引用关系" placement="right" size="large" open={open} onClose={onClose}>
      {auditMeta ? (
        <section className="evidence-drawer__audit" aria-label="风控与数据来源审计">
          <Descriptions size="small" column={1}>
            {auditMeta.latestDataAt !== undefined ? (
              <Descriptions.Item label="数据更新">{formatDate(auditMeta.latestDataAt)}</Descriptions.Item>
            ) : null}
            {auditMeta.provenanceLabel ? (
              <Descriptions.Item label="来源完整度">{auditMeta.provenanceLabel}</Descriptions.Item>
            ) : null}
            {auditMeta.cacheLabel ? (
              <Descriptions.Item label="本地缓存">{auditMeta.cacheLabel}</Descriptions.Item>
            ) : null}
            {auditMeta.sourceSummary ? (
              <Descriptions.Item label="来源核查">{auditMeta.sourceSummary}</Descriptions.Item>
            ) : null}
            {auditMeta.riskState ? (
              <Descriptions.Item label="风控状态">{auditMeta.riskState}</Descriptions.Item>
            ) : null}
            {auditMeta.riskPenalty !== undefined ? (
              <Descriptions.Item label="已验证风险扣分">{auditMeta.riskPenalty}</Descriptions.Item>
            ) : null}
            {auditMeta.softRiskCoverage ? (
              <Descriptions.Item label="软风险核查范围">{auditMeta.softRiskCoverage}</Descriptions.Item>
            ) : null}
          </Descriptions>
          {auditMeta.qualifiedRisk ? (
            <Typography.Paragraph type="secondary" style={{ marginTop: 8, marginBottom: 8 }}>
              {auditMeta.qualifiedRisk}
            </Typography.Paragraph>
          ) : null}
          {auditMeta.gaps && auditMeta.gaps.length > 0 ? (
            <ul className="workbench-gap-list" style={{ marginBottom: 12 }}>
              {auditMeta.gaps.map((gap) => <li key={gap}>{gap}</li>)}
            </ul>
          ) : null}
          <Divider style={{ margin: '12px 0 16px' }} />
        </section>
      ) : null}

      {missingSourceIds.length > 0 ? (
        <Typography.Paragraph type="warning">
          来源快照不完整：{missingSourceIds.join('、')}。缺失不代表来源不存在或风险不存在。
        </Typography.Paragraph>
      ) : null}

      {sources.length === 0 ? (
        <Empty description="来源不可用或未保存；不能据此推定没有相关来源。" />
      ) : (
        <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
          {sources.map((source) => (
            <article key={source.source_id} className="evidence-drawer__item">
              <Typography.Text strong>
                <Tag color="geekblue">{source.source_id}</Tag>
                {source.title}
              </Typography.Text>
              <div>
                {source.source_type} · {formatDate(source.published_at)} · 状态：{sourceStatusByDomain[source.source_type] ?? '未覆盖/数据不足'}
              </div>
              <div>{source.excerpt}</div>
            </article>
          ))}
        </Space>
      )}
    </Drawer>
  )
}

