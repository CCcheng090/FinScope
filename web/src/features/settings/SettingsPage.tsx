import { useQuery } from '@tanstack/react-query'
import { Card, Col, Descriptions, Row, Statistic, Tag, Typography } from 'antd'
import { dataAdapter } from '../../app/dataBoundary'
import { AppShell } from '../../components/layout/AppShell'
import { DataState } from '../../components/ui/DataState'

function displayTime(value: string | null) {
  return value ? new Date(value).toLocaleString('zh-CN', { hour12: false }) : '未记录'
}

export function SettingsPage() {
  const health = useQuery({ queryKey: ['health'], queryFn: ({ signal }) => dataAdapter.getHealth(signal), staleTime: 30_000 })
  const latestScan = useQuery({ queryKey: ['latest-scan'], queryFn: ({ signal }) => dataAdapter.getLatestScan(signal), staleTime: 30_000 })
  if (health.isLoading || latestScan.isLoading) return <AppShell title="系统设置"><DataState title="正在读取系统状态" detail="仅读取 SQLite 健康状态与最近缓存扫描记录。" /></AppShell>
  if (health.isError || latestScan.isError || !health.data) return <AppShell title="系统设置"><DataState tone="error" title="系统状态暂时无法加载" detail="未触发外部数据 Provider 或 LLM；请稍后重试。" /></AppShell>
  const scan = latestScan.data?.latest_scheduled_scan
  return <AppShell title="系统设置"><section className="settings-page">
    <Row gutter={[14, 14]}>
      <Col xs={24} md={8}><Card><Statistic title="SQLite 缓存" value={health.data.daily_bar_count} suffix="条日线" /><Typography.Text type="secondary">状态：{health.data.state}</Typography.Text></Card></Col>
      <Col xs={24} md={8}><Card><Statistic title="缓存最新时间" value={displayTime(health.data.latest_cache_at)} styles={{ content: { fontSize: 18 } }} /><Typography.Text type="secondary">时间未记录时不推断数据新鲜度。</Typography.Text></Card></Col>
      <Col xs={24} md={8}><Card><Typography.Text type="secondary">扫描覆盖范围</Typography.Text><Typography.Title level={4}>已启用自选股真实缓存</Typography.Title><Tag color="warning">沪深 300 自动扫描：尚未接通</Tag></Card></Col>
    </Row>
    <Card className="content-panel" title="数据与任务边界">
      <Descriptions column={1} size="small" bordered items={[
        { key: 'schema', label: 'SQLite Schema', children: health.data.schema_ready ? '已就绪' : '未就绪' },
        { key: 'scan', label: '最近扫描任务', children: scan ? '已有任务记录（详见今日候选任务台账）' : '尚无任务记录；不代表无风险或无数据缺口。' },
        { key: 'model', label: '模型调用', children: '页面加载、切换和查看本页不会调用 LLM。' },
        { key: 'provider', label: '外部数据', children: '仅用户明确点击强制刷新时允许请求外部 Provider。' },
        { key: 'version', label: '应用版本', children: health.data.app_version },
      ]} />
    </Card>
  </section></AppShell>
}
