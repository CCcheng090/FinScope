import { useEffect, type ReactNode } from 'react'
import { Spin } from 'antd'
import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom'
import { getAuthMode, refreshAuthSession } from './api/auth'
import { useAuthStore } from './app/authStore'
import { LoginPage } from './features/auth/LoginPage'
import { RegisterPage } from './features/auth/RegisterPage'
import { OverviewPage } from './features/overview/OverviewPage'
import { NotificationCenterPage } from './features/notifications/NotificationCenterPage'
import { ArchivePage } from './features/research/ArchivePage'
import { WorkbenchPage } from './features/research/WorkbenchPage'
import { OperationsPage } from './features/operations/OperationsPage'
import { SettingsPage } from './features/settings/SettingsPage'

// eslint-disable-next-line react-refresh/only-export-components
export const finscopeRoutes = {
  login: '/login',
  register: '/register',
  candidates: '/candidates',
  workbenchRoot: '/workbench',
  workbench: '/workbench/:tsCode',
  brief: '/briefs/:briefId',
  notifications: '/notifications',
  settings: '/settings',
  legacy: {
    overview: '/',
    watchlist: '/watchlist',
    watchlistStock: '/watchlist/:tsCode',
    briefs: '/research-runs',
  },
} as const

function LegacyWatchlistRedirect() {
  const { tsCode } = useParams()
  return <Navigate to={tsCode ? `/workbench/${encodeURIComponent(tsCode)}` : '/workbench'} replace />
}

function AuthGate({ children }: { children: ReactNode }) {
  const location = useLocation()
  const initialized = useAuthStore((state) => state.initialized)
  const authRequired = useAuthStore((state) => state.authRequired)
  const accessToken = useAuthStore((state) => state.accessToken)
  const setAuthMode = useAuthStore((state) => state.setAuthMode)
  const setSession = useAuthStore((state) => state.setSession)
  const markInitialized = useAuthStore((state) => state.markInitialized)

  useEffect(() => {
    if (initialized) return
    let active = true
    const controller = new AbortController()
    void (async () => {
      try {
        const mode = await getAuthMode(controller.signal)
        if (!active) return
        setAuthMode(mode.auth_required, mode.deployment_mode, mode.default_trial_brief_quota)
        if (mode.auth_required) {
          try {
            const session = await refreshAuthSession()
            if (!active) return
            setSession(session.access_token, session.user)
            return
          } catch {
            // No active HttpOnly refresh cookie; redirect to /login below.
          }
        }
      } catch {
        if (!active) return
        setAuthMode(false)
      }
      if (active) markInitialized()
    })()
    return () => {
      active = false
      controller.abort()
    }
  }, [initialized, markInitialized, setAuthMode, setSession])

  const isAuthPage = location.pathname === finscopeRoutes.login || location.pathname === finscopeRoutes.register

  if (!initialized) {
    if (isAuthPage) return <>{children}</>
    return (
      <div className="auth-shell">
        <div className="obsidian-backdrop-wrap" aria-hidden="true">
          <div className="obsidian-sculpture-layer obsidian-sculpture-layer--dimmed" />
          <div className="obsidian-atmosphere-layer" />
        </div>
        <div className="auth-loading">
          <Spin size="large" />
        </div>
      </div>
    )
  }

  if (authRequired && !accessToken && !isAuthPage) {
    const from = `${location.pathname}${location.search}`
    return <Navigate to={finscopeRoutes.login} state={{ from }} replace />
  }

  if (authRequired && accessToken && isAuthPage) {
    return <Navigate to={finscopeRoutes.candidates} replace />
  }

  return <>{children}</>
}

export default function App() {
  return (
    <AuthGate>
      <Routes>
        <Route path={finscopeRoutes.login} element={<LoginPage />} />
        <Route path={finscopeRoutes.register} element={<RegisterPage />} />
        <Route path={finscopeRoutes.candidates} element={<OverviewPage />} />
        <Route path={finscopeRoutes.workbenchRoot} element={<WorkbenchPage />} />
        <Route path={finscopeRoutes.workbench} element={<WorkbenchPage />} />
        <Route path="/briefs" element={<ArchivePage />} />
        <Route path={finscopeRoutes.brief} element={<ArchivePage />} />
        <Route path={finscopeRoutes.notifications} element={<NotificationCenterPage />} />
        <Route path={finscopeRoutes.settings} element={<SettingsPage />} />
        <Route path="/operations" element={<OperationsPage />} />
        <Route path={finscopeRoutes.legacy.overview} element={<Navigate to={finscopeRoutes.candidates} replace />} />
        <Route path={finscopeRoutes.legacy.watchlist} element={<Navigate to={finscopeRoutes.workbenchRoot} replace />} />
        <Route path={finscopeRoutes.legacy.watchlistStock} element={<LegacyWatchlistRedirect />} />
        <Route path={finscopeRoutes.legacy.briefs} element={<Navigate to="/briefs" replace />} />
        <Route path="*" element={<Navigate to={finscopeRoutes.candidates} replace />} />
      </Routes>
    </AuthGate>
  )
}
