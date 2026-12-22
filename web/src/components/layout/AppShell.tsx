import { useEffect, type ReactNode } from 'react'
import { BellOutlined, LogoutOutlined, SettingOutlined } from '@ant-design/icons'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Badge, Button, Dropdown, Popover, Tag, type MenuProps } from 'antd'
import { Link, NavLink, useLocation, useNavigate } from 'react-router-dom'
import { logoutSession } from '../../api/auth'
import { useAuthStore } from '../../app/authStore'
import { dataAdapter, getDataAdapter } from '../../app/dataBoundary'
import { useUiStore } from '../../app/uiStore'
import { NotificationPopover } from '../notifications/NotificationPopover'
import { PrimaryNav } from './PrimaryNav'

interface AppShellProps {
  title: string
  children: ReactNode
}

function FinScopeBrandMark() {
  return (
    <svg width="34" height="34" viewBox="0 0 36 36" fill="none" aria-hidden="true">
      <circle cx="18" cy="18" r="15.5" stroke="rgba(255,255,255,0.22)" strokeWidth="1.3" />
      <circle cx="18" cy="18" r="10.5" stroke="#8CF8B0" strokeWidth="1.75" strokeDasharray="46 18" strokeLinecap="round" />
      <circle cx="18" cy="18" r="5" stroke="rgba(255,255,255,0.9)" strokeWidth="1.6" />
      <circle cx="24" cy="9" r="2" fill="#8CF8B0" />
    </svg>
  )
}

export function AppShell({ title, children }: AppShellProps) {
  const location = useLocation()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const authRequired = useAuthStore((state) => state.authRequired)
  const user = useAuthStore((state) => state.user)
  const clearSession = useAuthStore((state) => state.clearSession)
  const unreadNotificationCount = useUiStore((state) => state.unreadNotificationCount)
  const setUnreadNotificationCount = useUiStore((state) => state.setUnreadNotificationCount)
  const developmentDataNotice = getDataAdapter().developmentDataNotice
  const isOverviewRoute = location.pathname === '/' || location.pathname === '/candidates'

  const handleLogout = async () => {
    try {
      await logoutSession()
    } catch {
      // Clear local session regardless of network response.
    }
    clearSession()
    queryClient.clear()
    navigate('/login', { replace: true })
  }

  const userInitials = user
    ? (user.display_name.trim() || user.email).slice(0, 2).toUpperCase()
    : 'FS'

  const accountMenuItems: MenuProps['items'] = user
    ? [
        {
          key: 'profile',
          disabled: true,
          label: (
            <div className="account-menu__header">
              <strong>{user.display_name}</strong>
              <small>{user.email}</small>
              <Tag color={user.role === 'admin' ? 'green' : 'blue'} style={{ marginTop: 4 }}>
                {user.role === 'admin' ? '管理员' : '内测用户'}
              </Tag>
              {user.role !== 'admin' && user.brief_quota && !user.brief_quota.unlimited ? (
                <small style={{ marginTop: 4 }}>
                  试用简报剩余 {user.brief_quota.remaining ?? 0} / {user.brief_quota.total} 次
                </small>
              ) : null}
            </div>
          ),
        },
        { type: 'divider' },
        {
          key: 'settings',
          icon: <SettingOutlined />,
          label: '系统设置',
          onClick: () => navigate('/settings'),
        },
        {
          key: 'logout',
          icon: <LogoutOutlined />,
          danger: true,
          label: '退出登录',
          onClick: () => { void handleLogout() },
        },
      ]
    : []

  const notificationsQuery = useQuery({
    queryKey: ['notifications'],
    queryFn: ({ signal }) => dataAdapter.getNotifications(signal),
    staleTime: 4_000,
    refetchInterval: 5_000,
  })

  useEffect(() => {
    if (notificationsQuery.data) {
      setUnreadNotificationCount(
        notificationsQuery.data.items.filter((item) => item.read_at === null).length,
      )
    }
  }, [notificationsQuery.data, setUnreadNotificationCount])

  return (
    <div className="obsidian-shell">
      <div className="obsidian-backdrop-wrap" aria-hidden="true">
        <div
          className={`obsidian-sculpture-layer${isOverviewRoute ? '' : ' obsidian-sculpture-layer--dimmed'}`}
        />
        <div className="obsidian-atmosphere-layer" />
      </div>

      <header className="obsidian-topbar">
        <div className="obsidian-topbar__inner">
          <NavLink className="obsidian-brand" to="/candidates" aria-label="FinScope">
            <FinScopeBrandMark />
            <span>FinScope</span>
          </NavLink>

          <PrimaryNav />

          <div className="obsidian-topbar__right">
            {authRequired && user && user.role !== 'admin' && user.brief_quota && !user.brief_quota.unlimited ? (
              <Link
                to="/settings"
                className={`topbar-quota-pill${(user.brief_quota.remaining ?? 0) === 0 ? ' is-empty' : ''}`}
                title="查看云端研究简报剩余试用次数"
              >
                <span>试用简报</span>
                <strong className="numeric">
                  {user.brief_quota.remaining ?? 0}/{user.brief_quota.total}
                </strong>
              </Link>
            ) : null}

            {developmentDataNotice ? (
              <Tag color="warning" className="top-status-bar__development">
                <span>{developmentDataNotice}</span>
              </Tag>
            ) : null}

            <Badge
              count={unreadNotificationCount}
              size="small"
              overflowCount={99}
              style={{ backgroundColor: '#8cf8b0', color: '#08150d', fontWeight: 700, boxShadow: '0 0 8px rgba(140, 248, 176, 0.5)' }}
            >
              <Popover
                content={<NotificationPopover />}
                trigger="click"
                placement="bottomRight"
                overlayClassName="notification-popover-overlay"
              >
                <Button
                  className="obsidian-circle-btn top-status-bar__notification"
                  type="text"
                  icon={<BellOutlined />}
                  aria-label="打开通知"
                />
              </Popover>
            </Badge>

            {authRequired && user ? (
              <Dropdown menu={{ items: accountMenuItems }} trigger={['click']} placement="bottomRight">
                <button type="button" className="obsidian-avatar-btn" aria-label="账号菜单">
                  <span>{userInitials}</span>
                </button>
              </Dropdown>
            ) : (
              <Link to="/settings" className="obsidian-avatar-btn" aria-label="快捷设置">
                <span>FS</span>
              </Link>
            )}
          </div>
        </div>
      </header>

      <main className="obsidian-main" id="main-content">
        <header className="workspace__header">
          <h1>{title}</h1>
        </header>
        {children}
      </main>

      <footer className="obsidian-footer">
        <div className="obsidian-footer__inner">
          <span className="obsidian-footer__brand">
            <i className="obsidian-footer__dot" aria-hidden="true" />
            <span>FinScope</span>
          </span>
          <span>仅作研究辅助，不构成投资建议</span>
        </div>
      </footer>
    </div>
  )
}
