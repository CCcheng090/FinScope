import { Collapse, Empty, Space, Tag, Typography } from 'antd'

import type { Assessment } from '../../types/api'
import { buildClaimLineage } from '../../features/research/claimLineage'

export function ClaimLineage({ assessments }: { assessments: Assessment[] }) {
  const lineage = buildClaimLineage(assessments)
  if (lineage.legacy) return <Typography.Text type="warning">该历史简报未保存领域结论引用链</Typography.Text>
  if (lineage.items.length === 0) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="本次简报没有可展示的 Bull/Bear 论据链路" />

  return <Collapse size="small" items={lineage.items.map((item) => ({
    key: item.claimId,
    label: <Space wrap><Tag color={item.agentName === 'bull_researcher' ? 'green' : 'red'}>{item.agentLabel}</Tag><Typography.Text>{item.claim}</Typography.Text></Space>,
    extra: <Typography.Text type="secondary">关联 {item.evidenceCount} 条来源</Typography.Text>,
    children: <Space orientation="vertical" size="small" style={{ width: '100%' }}>
      <Typography.Text type="secondary">该论据直接依据以下已归档结论：</Typography.Text>
      {item.parents.map((parent) => <div key={parent.claimId}><Tag color="blue">{parent.agentLabel}</Tag><Typography.Text>{parent.claim}</Typography.Text><Typography.Text type="secondary"> · {parent.evidenceCount} 条来源</Typography.Text></div>)}
    </Space>,
  }))} />
}
