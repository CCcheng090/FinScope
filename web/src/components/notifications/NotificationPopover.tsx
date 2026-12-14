import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Empty, Space, Tag, Typography } from 'antd'
import { useEffect } from 'react'
import { Link } from 'react-router-dom'

import { markAllNotificationsRead } from '../../api/actions'
import { markNotificationRead } from '../../api/notifications'
import { dataAdapter } from '../../app/dataBoundary'
import { useUiStore } from '../../app/uiStore'

export function NotificationPopover() {
  const queryClient = useQueryClient()
  const setUnread = useUiStore((state) => state.setUnreadNotificationCount)
  const query = useQuery({ queryKey: ['notifications'], queryFn: ({ signal }) => dataAdapter.getNotifications(signal), staleTime: 30_000 })
  const items = query.data?.items ?? []
  const unread = items.filter((item) => item.read_at === null).length
  useEffect(() => { setUnread(unread) }, [setUnread, unread])
  const refresh = () => {
    void queryClient.invalidateQueries({ queryKey: ['notifications'] })
    void queryClient.invalidateQueries({ queryKey: ['overview'] })
  }
  const markOne = useMutation({ mutationFn: markNotificationRead, onSuccess: refresh })
  const markAll = useMutation({ mutationFn: markAllNotificationsRead, onSuccess: () => { setUnread(0); refresh() } })

  return (
    <section className="notification-popover" aria-label="消息通知">
      <div className="notification-popover__heading">
        <strong>消息通知</strong>
        <Tag color={unread ? 'green' : 'default'}>{unread ? `${unread} 未读` : '全部已读'}</Tag>
      </div>
      <div className="notification-popover__body">
        {query.isLoading ? (
          <Typography.Text type="secondary">加载中…</Typography.Text>
        ) : query.isError ? (
          <Typography.Text type="danger">通知暂时无法加载，请稍后重试。</Typography.Text>
        ) : items.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无通知" />
        ) : (
          <Space orientation="vertical" size="small" style={{ width: '100%' }}>
            {items.slice(0, 8).map((item) => (
              <article className="notification-popover__item" key={item.notification_id}>
                <div>
                  <strong>{item.title}</strong>
                  {item.read_at === null ? <Tag color="green">未读</Tag> : <Tag>已读</Tag>}
                </div>
                <Typography.Paragraph>{item.body}</Typography.Paragraph>
                <div className="notification-popover__meta">
                  <span>{item.ts_code} · {new Date(item.created_at).toLocaleString('zh-CN', { hour12: false })}</span>
                  {item.read_at === null ? (
                    <Button
                      type="link"
                      size="small"
                      loading={markOne.isPending && markOne.variables === item.notification_id}
                      onClick={() => markOne.mutate(item.notification_id)}
                    >
                      标为已读
                    </Button>
                  ) : null}
                </div>
              </article>
            ))}
          </Space>
        )}
      </div>
      <div className="notification-popover__footer">
        <Button size="small" onClick={() => markAll.mutate()} disabled={unread === 0} loading={markAll.isPending}>
          全部标为已读
        </Button>
        <Link to="/notifications">查看全部通知</Link>
      </div>
    </section>
  )
}
