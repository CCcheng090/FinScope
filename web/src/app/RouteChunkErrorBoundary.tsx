import { Component, type ReactNode } from 'react'

export const CHUNK_RELOAD_STORAGE_KEY = 'finscope.route_chunk_reload'
const RELOAD_GUARD_WINDOW_MS = 60_000

const CHUNK_ERROR_PATTERNS = [
  /failed to fetch dynamically imported module/i,
  /importing a module script failed/i,
  /error loading dynamically imported module/i,
  /chunkloaderror/i,
  /loading (?:css )?chunk .* failed/i,
]

export function isChunkLoadError(error: unknown): boolean {
  if (!error) return false
  const name = error instanceof Error ? error.name : ''
  const message = error instanceof Error ? error.message : String(error)
  if (/chunkloaderror/i.test(name)) return true
  return CHUNK_ERROR_PATTERNS.some((pattern) => pattern.test(message))
}

function currentRouteKey(): string {
  if (typeof window === 'undefined') return '/'
  return `${window.location.pathname}${window.location.search}`
}

function readReloadGuard(storage: Storage | null): { path: string; ts: number } | null {
  if (!storage) return null
  try {
    const raw = storage.getItem(CHUNK_RELOAD_STORAGE_KEY)
    if (!raw) return null
    const parsed: unknown = JSON.parse(raw)
    if (
      typeof parsed === 'object'
      && parsed !== null
      && typeof (parsed as { path?: unknown }).path === 'string'
      && typeof (parsed as { ts?: unknown }).ts === 'number'
    ) {
      return parsed as { path: string; ts: number }
    }
  } catch {
    // Ignore storage read errors in private browsing / restricted environments.
  }
  return null
}

function writeReloadGuard(storage: Storage | null, path: string, ts: number): boolean {
  if (!storage) return false
  try {
    storage.setItem(CHUNK_RELOAD_STORAGE_KEY, JSON.stringify({ path, ts }))
    const verified = readReloadGuard(storage)
    return Boolean(verified && verified.path === path && verified.ts === ts)
  } catch {
    return false
  }
}

function clearReloadGuard(storage: Storage | null): void {
  if (!storage) return
  try {
    storage.removeItem(CHUNK_RELOAD_STORAGE_KEY)
  } catch {
    // Ignore storage errors.
  }
}

function safeSessionStorage(): Storage | null {
  try {
    return typeof window !== 'undefined' ? window.sessionStorage : null
  } catch {
    return null
  }
}

export interface RouteChunkErrorBoundaryProps {
  children: ReactNode
  onReload?: () => void
  storage?: Storage | null
  now?: () => number
}

interface RouteChunkErrorBoundaryState {
  hasError: boolean
  isChunkError: boolean
  reloading: boolean
}

export class RouteChunkErrorBoundary extends Component<
  RouteChunkErrorBoundaryProps,
  RouteChunkErrorBoundaryState
> {
  state: RouteChunkErrorBoundaryState = {
    hasError: false,
    isChunkError: false,
    reloading: false,
  }

  static getDerivedStateFromError(error: Error): RouteChunkErrorBoundaryState {
    return {
      hasError: true,
      isChunkError: isChunkLoadError(error),
      reloading: false,
    }
  }

  componentDidCatch(error: Error): void {
    if (!isChunkLoadError(error)) {
      return
    }
    const storage = this.props.storage !== undefined ? this.props.storage : safeSessionStorage()
    const nowMs = this.props.now ? this.props.now() : Date.now()
    const routeKey = currentRouteKey()
    const previous = readReloadGuard(storage)
    const alreadyRetried = Boolean(
      previous
      && previous.path === routeKey
      && nowMs - previous.ts < RELOAD_GUARD_WINDOW_MS,
    )
    if (!alreadyRetried && writeReloadGuard(storage, routeKey, nowMs)) {
      this.setState({ reloading: true })
      const reload = this.props.onReload ?? (() => window.location.reload())
      reload()
    }
  }

  private handleManualReload = () => {
    const storage = this.props.storage !== undefined ? this.props.storage : safeSessionStorage()
    clearReloadGuard(storage)
    const reload = this.props.onReload ?? (() => window.location.reload())
    reload()
  }

  private handleRetryRender = () => {
    this.setState({ hasError: false, isChunkError: false, reloading: false })
  }

  render(): ReactNode {
    if (!this.state.hasError) {
      return this.props.children
    }
    if (this.state.reloading) {
      return (
        <div className="route-chunk-fallback" role="status" aria-live="polite">
          <div className="route-chunk-fallback__card">
            <strong>检测到页面版本已更新，正在重新加载资源…</strong>
          </div>
        </div>
      )
    }
    return (
      <div className="route-chunk-fallback" role="alert">
        <div className="route-chunk-fallback__card">
          <strong>{this.state.isChunkError ? '页面静态资源已更新或加载失败' : '页面渲染遇到异常'}</strong>
          <p style={{ margin: 0, color: 'rgba(244, 247, 250, 0.7)', fontSize: 13 }}>
            {this.state.isChunkError
              ? '当前标签页引用的旧版模块已失效，保留当前地址并重新加载即可恢复访问。'
              : '请重试当前视图或刷新页面以恢复。'}
          </p>
          <div style={{ display: 'flex', gap: 10, justifyContent: 'center', marginTop: 6 }}>
            <button type="button" className="ant-btn ant-btn-primary" onClick={this.handleManualReload}>
              重新加载页面
            </button>
            <button type="button" className="ant-btn ant-btn-default" onClick={this.handleRetryRender}>
              重试渲染
            </button>
          </div>
        </div>
      </div>
    )
  }
}
