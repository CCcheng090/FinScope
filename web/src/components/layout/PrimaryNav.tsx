import { NavLink } from 'react-router-dom'
import { BellOutlined, FileTextOutlined, FundViewOutlined, SettingOutlined, StarOutlined } from '@ant-design/icons'
import type { ReactNode } from 'react'
import { useUiStore } from '../../app/uiStore'

type NavItem = { to: string; label: string; icon: ReactNode; end?: boolean }

const navItems: NavItem[] = [
  { to: '/candidates', label: '今日候选', icon: <FundViewOutlined />, end: true },
  { to: '/watchlist', label: '自选股', icon: <StarOutlined /> },
  { to: '/briefs', label: '研究简报', icon: <FileTextOutlined /> },
  { to: '/notifications', label: '通知中心', icon: <BellOutlined /> },
  { to: '/settings', label: '系统设置', icon: <SettingOutlined /> },
]

export function PrimaryNav() {
  const unreadNotificationCount = useUiStore((state) => state.unreadNotificationCount)
  return (
    <nav className="primary-nav" aria-label="主导航">
      <NavLink className="brand" to="/candidates" aria-label="FinScope"><span className="brand__mark">F</span><span>FinScope</span></NavLink>
      <p className="primary-nav__section">研究工作台</p>
      <div className="primary-nav__links">
        {navItems.map((item) => (
          <NavLink key={item.label} to={item.to} end={item.end} className="primary-nav__link" title={item.label}>
            <span aria-hidden="true">{item.icon}</span>
            <span>{item.label}</span>
            {item.label === '通知中心' && unreadNotificationCount > 0 ? <small>{unreadNotificationCount}</small> : null}
          </NavLink>
        ))}
      </div>
    </nav>
  )
}
