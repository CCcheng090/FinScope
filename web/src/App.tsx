import { lazy, Suspense, useEffect, type ReactNode } from 'react'
import { Spin } from 'antd'
import { Navigate, Route, Routes, useLocation, useParams } from 'react-router-dom'
import { getAuthMode, refreshAuthSession } from './api/auth'
import { useAuthStore } from './app/authStore'
import { RouteChunkErrorBoundary } from './app/RouteChunkErrorBoundary'
import { routeLoaders } from './utils/prefetch'

const LoginPage = lazy(() => routeLoaders.login().then((m) => ({ default: m.LoginPage })))
const RegisterPage = lazy(() => routeLoaders.register().then((m) => ({ default: m.RegisterPage })))
const OverviewPage = lazy(() => routeLoaders.candidates().then((m) => ({ default: m.OverviewPage })))
const WorkbenchPage = lazy(() => routeLoaders.workbench().then((m) => ({ default: m.WorkbenchPage })))
const ArchivePage = lazy(() => routeLoaders.briefs().then((m) => ({ default: m.ArchivePage })))
const NotificationCenterPage = lazy(() =>
  routeLoaders.notifications().then((m) => ({ default: m.NotificationCenterPage })),
)
const SettingsPage = lazy(() => routeLoaders.settings().then((m) => ({ default: m.SettingsPage })))
const OperationsPage = lazy(() => routeLoaders.operations().then((m) => ({ default: m.OperationsPage })))

function RouteLoadingFallback() {
  return (
    <div className="route-loading-skeleton" role="status" aria-live="polite" aria-label="正在加载页面模块">
      <div className="auth-loading">
        <Spin size="large" />
      </div>
    </div>
  )
}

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

function RedirectWithFallback({ to }: { to: string }) {
  return (
    <>
      <Navigate to={to} replace />
      <RouteLoadingFallback />
    </>
  )
}

function LegacyWatchlistRedirect() {
  const { tsCode } = useParams()
  return <RedirectWithFallback to={tsCode ? `/workbench/${encodeURIComponent(tsCode)}` : '/workbench'} />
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
      <RouteChunkErrorBoundary>
        <Suspense fallback={<RouteLoadingFallback />}>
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
            <Route path={finscopeRoutes.legacy.overview} element={<RedirectWithFallback to={finscopeRoutes.candidates} />} />
            <Route path={finscopeRoutes.legacy.watchlist} element={<RedirectWithFallback to={finscopeRoutes.workbenchRoot} />} />
            <Route path={finscopeRoutes.legacy.watchlistStock} element={<LegacyWatchlistRedirect />} />
            <Route path={finscopeRoutes.legacy.briefs} element={<RedirectWithFallback to="/briefs" />} />
            <Route path="*" element={<RedirectWithFallback to={finscopeRoutes.candidates} />} />
          </Routes>
        </Suspense>
      </RouteChunkErrorBoundary>
    </AuthGate>
  )
}
