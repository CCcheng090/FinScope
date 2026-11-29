import { useEffect, type ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Badge, Button, Layout, Popover, Tag } from 'antd'
import { dataAdapter, getDataAdapter } from '../../app/dataBoundary'
import { useUiStore } from '../../app/uiStore'
import { NotificationPopover } from '../notifications/NotificationPopover'
import { PrimaryNav } from './PrimaryNav'

interface AppShellProps {
  title: string
  children: ReactNode
}

export function AppShell({ title, children }: AppShellProps) {
  const unreadNotificationCount = useUiStore((state) => state.unreadNotificationCount)
  const setUnreadNotificationCount = useUiStore((state) => state.setUnreadNotificationCount)
  const developmentDataNotice = getDataAdapter().developmentDataNotice
  const notificationsQuery = useQuery({
    queryKey: ['notifications'],
    queryFn: ({ signal }) => dataAdapter.getNotifications(signal),
    staleTime: 4_000,
    refetchInterval: 5_000,
  })
  useEffect(() => {
    if (notificationsQuery.data) setUnreadNotificationCount(
      notificationsQuery.data.items.filter((item) => item.read_at === null).length,
    )
  }, [notificationsQuery.data, setUnreadNotificationCount])
  return (
    <Layout className="app-shell" hasSider>
      <Layout.Sider className="app-shell__sider" width={224} trigger={null} theme="dark">
        <PrimaryNav />
      </Layout.Sider>
      <Layout className="app-shell__workspace-layout">
        <Layout.Header className="top-status-bar">
          <Tag color="processing">只读缓存视图</Tag>
          {developmentDataNotice ? <Tag color="warning" className="top-status-bar__development"><span>{developmentDataNotice}</span></Tag> : null}
          <div className="top-status-bar__right">
            <span>页面加载不触发外部数据或模型</span>
            <Badge count={unreadNotificationCount} size="small" overflowCount={99}>
              <Popover content={<NotificationPopover />} trigger="click" placement="bottomRight" overlayClassName="notification-popover-overlay">
                <Button className="top-status-bar__notification" type="text" aria-label="打开通知">通知</Button>
              </Popover>
            </Badge>
          </div>
        </Layout.Header>
        <div className="ant-layout-content workspace">
          <main className="workspace" id="main-content">
            <header className="workspace__header">
              <div>
                <p className="eyebrow">FinScope · A 股研究辅助</p>
                <h1>{title}</h1>
              </div>
            </header>
            {children}
          </main>
        </div>
      </Layout>
    </Layout>
  )
}
