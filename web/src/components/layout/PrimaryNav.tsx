import { NavLink } from 'react-router-dom'
import { BellOutlined, FileTextOutlined, FundViewOutlined, LineChartOutlined, SettingOutlined } from '@ant-design/icons'
import type { ReactNode } from 'react'
import { useUiStore } from '../../app/uiStore'
import { prefetchRouteChunk, type RouteChunkKey } from '../../utils/prefetch'

type NavItem = { to: string; label: string; icon: ReactNode; chunkKey: RouteChunkKey; end?: boolean }

const navItems: NavItem[] = [
  { to: '/candidates', label: '今日候选', icon: <FundViewOutlined />, chunkKey: 'candidates', end: true },
  { to: '/workbench', label: '研究工作台', icon: <LineChartOutlined />, chunkKey: 'workbench' },
  { to: '/briefs', label: '研究简报', icon: <FileTextOutlined />, chunkKey: 'briefs' },
  { to: '/notifications', label: '通知中心', icon: <BellOutlined />, chunkKey: 'notifications' },
  { to: '/settings', label: '系统设置', icon: <SettingOutlined />, chunkKey: 'settings' },
]

export function PrimaryNav() {
  const unreadNotificationCount = useUiStore((state) => state.unreadNotificationCount)
  return (
    <nav className="primary-nav" aria-label="主导航">
      <div className="primary-nav__links">
        {navItems.map((item) => (
          <NavLink
            key={item.label}
            to={item.to}
            end={item.end}
            className="primary-nav__link"
            title={item.label}
            onMouseEnter={() => prefetchRouteChunk(item.chunkKey, { immediate: true })}
            onFocus={() => prefetchRouteChunk(item.chunkKey, { immediate: true })}
          >
            <span className="primary-nav__icon" aria-hidden="true">{item.icon}</span>
            <span>{item.label}</span>
            {item.label === '通知中心' && unreadNotificationCount > 0 ? (
              <span className="primary-nav__badge">{unreadNotificationCount}</span>
            ) : null}
          </NavLink>
        ))}
      </div>
    </nav>
  )
}
