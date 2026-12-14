import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Badge, Button, Card, Empty, Segmented, Space, Tag, Typography, message } from 'antd'
import { markAllNotificationsRead } from '../../api/actions'
import { dataAdapter } from '../../app/dataBoundary'
import { useUiStore } from '../../app/uiStore'
import { AppShell } from '../../components/layout/AppShell'
import { DataState } from '../../components/ui/DataState'
import type { NotificationFilter } from '../../app/uiStore'
import type { NotificationItem } from '../../types/api'

function matchesFilter(item: NotificationItem, filter: NotificationFilter) {
  if (filter === 'unread') return item.read_at === null
  if (filter === 'risk') return /risk|风险|熔断/i.test(`${item.category} ${item.title} ${item.body}`)
  return true
}

export function NotificationCenterPage() {
  const queryClient = useQueryClient()
  const filter = useUiStore((state) => state.notificationFilter)
  const setFilter = useUiStore((state) => state.setNotificationFilter)
  const setUnread = useUiStore((state) => state.setUnreadNotificationCount)
  const query = useQuery({ queryKey: ['notifications'], queryFn: ({ signal }) => dataAdapter.getNotifications(signal), staleTime: 30_000 })
  const [messageApi, messageContext] = message.useMessage()
  const items = query.data?.items ?? []
  const unread = items.filter((item) => item.read_at === null).length
  const visibleItems = items.filter((item) => matchesFilter(item, filter))
  const markAll = async () => {
    try {
      const result = await markAllNotificationsRead()
      setUnread(0)
      await Promise.all([queryClient.invalidateQueries({ queryKey: ['notifications'] }), queryClient.invalidateQueries({ queryKey: ['overview'] })])
      messageApi.success(`已标记 ${result.changed_count} 条提醒为已读`)
    } catch { messageApi.error('标记已读失败，请稍后重试') }
  }
  if (query.isLoading) return <AppShell title="通知中心"><DataState title="正在读取站内提醒" detail="加载中…" /></AppShell>
  if (query.isError) return <AppShell title="通知中心"><DataState tone="error" title="提醒暂时无法加载" detail="请稍后重试。" /></AppShell>
  return (
    <AppShell title="通知中心">
      <section className="notification-center">
        {messageContext}
        <Card
          className="content-panel"
          title={
            <Space>
              <span>站内提醒</span>
              <Badge count={unread} showZero style={{ backgroundColor: '#8cf8b0', color: '#08150d', fontWeight: 700 }} />
            </Space>
          }
          extra={<Button onClick={() => void markAll()} disabled={unread === 0}>全部标为已读</Button>}
        >
          <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
            <Segmented<NotificationFilter>
              value={filter}
              onChange={setFilter}
              options={[
                { label: '全部', value: 'all' },
                { label: '未读', value: 'unread' },
                { label: '风险', value: 'risk' },
              ]}
            />
            {visibleItems.length === 0 ? (
              <Empty description="暂无提醒" />
            ) : (
              <Space orientation="vertical" size="small" style={{ width: '100%' }}>
                {visibleItems.map((item) => (
                  <article className="notification-item" key={item.notification_id}>
                    <Space>
                      <strong>{item.title}</strong>
                      {item.read_at === null ? <Tag color="green">未读</Tag> : <Tag>已读</Tag>}
                    </Space>
                    <Typography.Paragraph style={{ margin: '6px 0' }}>{item.body}</Typography.Paragraph>
                    <Typography.Text type="secondary" className="numeric">
                      {item.ts_code} · {item.category} · {new Date(item.created_at).toLocaleString('zh-CN', { hour12: false })}
                    </Typography.Text>
                  </article>
                ))}
              </Space>
            )}
          </Space>
        </Card>
      </section>
    </AppShell>
  )
}
