import { SyncOutlined } from '@ant-design/icons'
import { Button, Progress, Space, Typography } from 'antd'
import type { WarmupStatus } from '../../types/api'

interface WarmupStatusBarProps {
  status: WarmupStatus | undefined
  totalCount: number
  latestAsOf: string | null
  triggering: boolean
  onRefresh: () => void
}

function formatAsOf(value: string | null | undefined): string | null {
  if (!value) return null
  const text = value.trim()
  if (/^\d{4}-\d{2}-\d{2}/.test(text)) return text.slice(0, 10)
  const parsed = new Date(text)
  return Number.isNaN(parsed.getTime()) ? text : parsed.toISOString().slice(0, 10)
}

export function WarmupStatusBar({
  status,
  totalCount,
  latestAsOf,
  triggering,
  onRefresh,
}: WarmupStatusBarProps) {
  const isSyncing = status?.state === 'syncing'
  const effectiveTotal = Math.max(totalCount, status?.total_count ?? 0)
  const dateLabel = formatAsOf(status?.data_as_of ?? latestAsOf)

  return (
    <section className="warmup-bar" aria-label="全市场数据状态">
      {isSyncing ? (
        <div className="warmup-bar__syncing">
          <div className="warmup-bar__syncing-text">
            <SyncOutlined spin className="warmup-bar__icon" />
            <Typography.Text strong>{status.stage_label}</Typography.Text>
            {effectiveTotal > 0 ? (
              <Typography.Text type="secondary" className="numeric">
                {effectiveTotal.toLocaleString('zh-CN')}
              </Typography.Text>
            ) : null}
          </div>
          <div className="warmup-bar__progress">
            <Progress percent={status.progress_percent} size="small" status="active" strokeColor="#8cf8b0" />
          </div>
        </div>
      ) : (
        <div className="warmup-bar__ready">
          <Space size={10}>
            <span className={`warmup-bar__dot warmup-bar__dot--${status?.state === 'failed' ? 'warn' : 'ready'}`} />
            <Typography.Text className="numeric">
              {effectiveTotal > 0
                ? `全市场 ${effectiveTotal.toLocaleString('zh-CN')}${dateLabel ? ` · ${dateLabel}` : ''}`
                : status?.stage_label ?? '等待同步'}
            </Typography.Text>
          </Space>
          <Button
            size="small"
            type="text"
            icon={<SyncOutlined spin={triggering} />}
            loading={triggering}
            onClick={onRefresh}
            aria-label="同步最新数据"
          >
            更新数据
          </Button>
        </div>
      )}
    </section>
  )
}
