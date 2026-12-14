import { Navigate, Route, Routes, useParams } from 'react-router-dom'
import { OverviewPage } from './features/overview/OverviewPage'
import { NotificationCenterPage } from './features/notifications/NotificationCenterPage'
import { ArchivePage } from './features/research/ArchivePage'
import { WorkbenchPage } from './features/research/WorkbenchPage'
import { OperationsPage } from './features/operations/OperationsPage'
import { SettingsPage } from './features/settings/SettingsPage'

// eslint-disable-next-line react-refresh/only-export-components
export const finscopeRoutes = {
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

export default function App() {
  return (
    <Routes>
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
  )
}
