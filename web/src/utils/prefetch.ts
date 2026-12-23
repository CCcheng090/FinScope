export const routeLoaders = {
  login: () => import('../features/auth/LoginPage'),
  register: () => import('../features/auth/RegisterPage'),
  candidates: () => import('../features/overview/OverviewPage'),
  workbench: () => import('../features/research/WorkbenchPage'),
  briefs: () => import('../features/research/ArchivePage'),
  notifications: () => import('../features/notifications/NotificationCenterPage'),
  settings: () => import('../features/settings/SettingsPage'),
  operations: () => import('../features/operations/OperationsPage'),
} as const

export type RouteChunkKey = keyof typeof routeLoaders

interface NetworkInformationLike {
  saveData?: boolean
  effectiveType?: string
}

interface NavigatorWithConnection {
  connection?: NetworkInformationLike
}

const prefetchedChunks = new Set<RouteChunkKey>()

export function shouldSkipPrefetch(nav?: NavigatorWithConnection): boolean {
  const target = nav ?? (typeof navigator !== 'undefined' ? (navigator as NavigatorWithConnection) : undefined)
  const conn = target?.connection
  if (!conn) return false
  if (conn.saveData === true) return true
  if (conn.effectiveType === '2g' || conn.effectiveType === 'slow-2g') return true
  return false
}

function triggerStaticLoad(key: RouteChunkKey): void {
  if (prefetchedChunks.has(key)) return
  prefetchedChunks.add(key)
  void routeLoaders[key]().catch(() => {
    prefetchedChunks.delete(key)
  })
}

export function prefetchRouteChunk(
  key: RouteChunkKey,
  options: { immediate?: boolean } = {},
): void {
  if (prefetchedChunks.has(key) || shouldSkipPrefetch()) {
    return
  }
  if (options.immediate) {
    triggerStaticLoad(key)
    return
  }
  if (typeof window === 'undefined') {
    return
  }
  const win = window as Window & {
    requestIdleCallback?: (cb: () => void, opts?: { timeout?: number }) => number
  }
  if (typeof win.requestIdleCallback === 'function') {
    win.requestIdleCallback(() => {
      if (!shouldSkipPrefetch()) {
        triggerStaticLoad(key)
      }
    }, { timeout: 2_000 })
    return
  }
  window.setTimeout(() => {
    if (!shouldSkipPrefetch()) {
      triggerStaticLoad(key)
    }
  }, 300)
}

export function resetPrefetchStateForTests(): void {
  prefetchedChunks.clear()
}
