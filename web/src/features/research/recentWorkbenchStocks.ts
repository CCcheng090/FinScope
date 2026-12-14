const RECENT_STORAGE_KEY = 'finscope.recent_workbench_stocks'
const MAX_RECENT_STOCKS = 6

export interface RecentWorkbenchStock {
  ts_code: string
  name: string
}

export function loadRecentWorkbenchStocks(): RecentWorkbenchStock[] {
  try {
    const raw = window.localStorage.getItem(RECENT_STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw) as unknown
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter(
        (item): item is RecentWorkbenchStock =>
          typeof item === 'object'
          && item !== null
          && typeof (item as Record<string, unknown>).ts_code === 'string'
          && typeof (item as Record<string, unknown>).name === 'string',
      )
      .slice(0, MAX_RECENT_STOCKS)
  } catch {
    return []
  }
}

export function recordRecentWorkbenchStock(tsCode: string, name: string): void {
  if (!tsCode.trim() || !name.trim()) return
  try {
    const existing = loadRecentWorkbenchStocks().filter((item) => item.ts_code !== tsCode)
    const next = [{ ts_code: tsCode, name }, ...existing].slice(0, MAX_RECENT_STOCKS)
    window.localStorage.setItem(RECENT_STORAGE_KEY, JSON.stringify(next))
  } catch {
    // Ignore storage quota / private mode failures cleanly
  }
}
