import { Navigate, Route, Routes, useParams } from 'react-router-dom'
import { OverviewPage } from './features/overview/OverviewPage'
import { NotificationCenterPage } from './features/notifications/NotificationCenterPage'
import { ArchivePage } from './features/research/ArchivePage'
import { WorkbenchPage } from './features/research/WorkbenchPage'
import { WatchlistPage } from './features/watchlist/WatchlistPage'
import { OperationsPage } from './features/operations/OperationsPage'
import { SettingsPage } from './features/settings/SettingsPage'

// eslint-disable-next-line react-refresh/only-export-components
export const finscopeRoutes = {
  candidates: '/candidates',
  workbench: '/watchlist/:tsCode',
  brief: '/briefs/:briefId',
  notifications: '/notifications',
  settings: '/settings',
  legacy: {
    overview: '/',
    workbench: '/workbench/:tsCode',
    briefs: '/research-runs',
  },
} as const

function LegacyWorkbenchRedirect() {
  const { tsCode } = useParams()
  return <Navigate to={tsCode ? `/watchlist/${encodeURIComponent(tsCode)}` : '/watchlist'} replace />
}

export default function App() {
  return (
    <Routes>
      <Route path={finscopeRoutes.candidates} element={<OverviewPage />} />
      <Route path="/watchlist" element={<WatchlistPage />} />
      <Route path={finscopeRoutes.workbench} element={<WorkbenchPage />} />
      <Route path="/briefs" element={<ArchivePage />} />
      <Route path={finscopeRoutes.brief} element={<ArchivePage />} />
      <Route path={finscopeRoutes.notifications} element={<NotificationCenterPage />} />
      <Route path={finscopeRoutes.settings} element={<SettingsPage />} />
      <Route path="/operations" element={<OperationsPage />} />
      <Route path={finscopeRoutes.legacy.overview} element={<Navigate to={finscopeRoutes.candidates} replace />} />
      <Route path="/workbench" element={<Navigate to="/watchlist" replace />} />
      <Route path={finscopeRoutes.legacy.workbench} element={<LegacyWorkbenchRedirect />} />
      <Route path={finscopeRoutes.legacy.briefs} element={<Navigate to="/briefs" replace />} />
      <Route path="*" element={<Navigate to={finscopeRoutes.candidates} replace />} />
    </Routes>
  )
}
