import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  CHUNK_RELOAD_STORAGE_KEY,
  isChunkLoadError,
  RouteChunkErrorBoundary,
} from './RouteChunkErrorBoundary'

function Thrower({ error }: { error: Error }): never {
  throw error
}

afterEach(() => {
  cleanup()
  window.sessionStorage.clear()
  vi.restoreAllMocks()
})

describe('RouteChunkErrorBoundary', () => {
  it('recognizes dynamic import / chunk load failures', () => {
    expect(isChunkLoadError(new TypeError('Failed to fetch dynamically imported module: /assets/Overview.js'))).toBe(true)
    expect(isChunkLoadError(new Error('ChunkLoadError: Loading chunk 4 failed'))).toBe(true)
    expect(isChunkLoadError(new Error('regular render error'))).toBe(false)
  })

  it('auto-reloads at most once per URL on chunk load failure and falls back cleanly on repeat failure', () => {
    const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const onReload = vi.fn()
    const chunkErr = new TypeError('Failed to fetch dynamically imported module: https://app/assets/WorkbenchPage.js')

    // First failure triggers controlled single reload and writes sessionStorage guard
    const first = render(
      <RouteChunkErrorBoundary onReload={onReload} now={() => 10_000}>
        <Thrower error={chunkErr} />
      </RouteChunkErrorBoundary>,
    )
    expect(onReload).toHaveBeenCalledTimes(1)
    expect(window.sessionStorage.getItem(CHUNK_RELOAD_STORAGE_KEY)).toContain('10000')
    first.unmount()

    // Second failure within guard window does NOT trigger another automatic reload
    render(
      <RouteChunkErrorBoundary onReload={onReload} now={() => 25_000}>
        <Thrower error={chunkErr} />
      </RouteChunkErrorBoundary>,
    )
    expect(onReload).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('alert')).toBeVisible()
    expect(screen.getByText('页面静态资源已更新或加载失败')).toBeVisible()

    // Explicit manual reload clears guard and calls reload once
    fireEvent.click(screen.getByRole('button', { name: '重新加载页面' }))
    expect(onReload).toHaveBeenCalledTimes(2)
    expect(window.sessionStorage.getItem(CHUNK_RELOAD_STORAGE_KEY)).toBeNull()
    consoleErrorSpy.mockRestore()
  })

  it('does not auto-reload when sessionStorage is unavailable or throws on write', () => {
    const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const onReload = vi.fn()
    const chunkErr = new TypeError('Failed to fetch dynamically imported module: https://app/assets/WorkbenchPage.js')

    const brokenStorage = {
      getItem: () => null,
      setItem: () => {
        throw new DOMException('Blocked', 'SecurityError')
      },
      removeItem: () => {},
      clear: () => {},
      key: () => null,
      length: 0,
    } as Storage

    render(
      <RouteChunkErrorBoundary onReload={onReload} storage={brokenStorage}>
        <Thrower error={chunkErr} />
      </RouteChunkErrorBoundary>,
    )

    expect(onReload).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toBeVisible()
    expect(screen.getByText('页面静态资源已更新或加载失败')).toBeVisible()

    // Explicit manual reload still works when user clicks the button
    fireEvent.click(screen.getByRole('button', { name: '重新加载页面' }))
    expect(onReload).toHaveBeenCalledTimes(1)
    consoleErrorSpy.mockRestore()
  })

  it('does not auto-reload on non-chunk render errors', () => {
    const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    const onReload = vi.fn()

    render(
      <RouteChunkErrorBoundary onReload={onReload}>
        <Thrower error={new Error('unexpected runtime failure')} />
      </RouteChunkErrorBoundary>,
    )

    expect(onReload).not.toHaveBeenCalled()
    expect(screen.getByText('页面渲染遇到异常')).toBeVisible()
    consoleErrorSpy.mockRestore()
  })
})
