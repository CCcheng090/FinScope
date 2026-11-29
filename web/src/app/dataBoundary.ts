import { getNotifications } from '../api/notifications'
import { getHealth, getLatestScan } from '../api/operations'
import { getOverview } from '../api/overview'
import { deleteResearchRun, getResearchRun, getResearchRuns } from '../api/research'
import { getDailyBars, getStocks, getWorkbench } from '../api/stocks'
import type { DailyBarRange, DailyBarSeries, Health, LatestScanResult, NotificationList, Overview, ResearchRunDeletion, ResearchRunDetail, ResearchRunListItem, StockList, Workbench } from '../types/api'

export type DataMode = 'api' | 'mock'
type ClientEnvironment = Record<string, string | undefined>

export interface DataAdapter {
  kind: DataMode
  developmentDataNotice?: string
  getOverview: (signal?: AbortSignal) => Promise<Overview>
  getStocks: (query?: string, enabled?: boolean, signal?: AbortSignal) => Promise<StockList>
  getWorkbench: (tsCode: string, signal?: AbortSignal) => Promise<Workbench>
  getDailyBars: (tsCode: string, range: DailyBarRange, signal?: AbortSignal) => Promise<DailyBarSeries>
  getResearchRuns: (signal?: AbortSignal) => Promise<{ items: ResearchRunListItem[] }>
  getResearchRun: (briefId: string, signal?: AbortSignal) => Promise<ResearchRunDetail>
  deleteResearchRun: (briefId: string) => Promise<ResearchRunDeletion>
  getNotifications: (signal?: AbortSignal) => Promise<NotificationList>
  getHealth: (signal?: AbortSignal) => Promise<Health>
  getLatestScan: (signal?: AbortSignal) => Promise<LatestScanResult>
}

export function getDataMode(environment: ClientEnvironment = import.meta.env): DataMode {
  return environment.VITE_DATA_MODE === 'mock' ? 'mock' : 'api'
}

const apiAdapter: DataAdapter = {
  kind: 'api',
  getOverview,
  getStocks,
  getWorkbench,
  getDailyBars,
  getResearchRuns,
  getResearchRun,
  deleteResearchRun,
  getNotifications,
  getHealth,
  getLatestScan,
}

const emptyDevelopmentOverview: Overview = {
  scan_scope: '开发数据：未连接真实缓存',
  csi300_scan: { status: '开发模式未接入', member_count: 0, cached_count: 0, checked_at: null, as_of: null, error_code: null },
  latest_scheduled_scan: null,
  candidates: [],
  csi300_candidates: [],
  unread_notifications: { count: 0 },
}

const mockAdapter: DataAdapter = {
  kind: 'mock',
  developmentDataNotice: '开发数据：仅用于界面联调，不代表真实缓存、评分、风险或研究结论。',
  getOverview: async () => emptyDevelopmentOverview,
  getStocks: async () => ({ items: [] }),
  getWorkbench: async () => { throw new Error('开发数据未提供单股研究事实') },
  getDailyBars: async (_tsCode, range) => ({ ts_code: 'DEVELOPMENT', requested_range: range, state: '开发数据未接入', available_from: null, available_to: null, total_count: 0, bars: [] }),
  getResearchRuns: async () => ({ items: [] }),
  getResearchRun: async () => { throw new Error('开发数据未提供历史研究简报') },
  deleteResearchRun: async () => { throw new Error('开发数据未提供历史研究简报') },
  getNotifications: async () => ({ items: [] }),
  getHealth: async () => ({ schema_ready: false, daily_bar_count: 0, latest_cache_at: null, latest_scheduled_scan: null, state: '开发数据未接入系统状态', app_version: 'development-mock' }),
  getLatestScan: async () => ({ latest_scheduled_scan: null }),
}

/**
 * The adapter is the sole switch between real FastAPI data and explicitly
 * enabled development fixtures. API mode is deliberately the safe default.
 */
export function createDataAdapter(environment: ClientEnvironment = import.meta.env): DataAdapter {
  return getDataMode(environment) === 'mock' ? mockAdapter : apiAdapter
}

let currentDataAdapter = createDataAdapter()

/** Stable application adapter reference; Vite selects its mode at startup. */
export const dataAdapter: DataAdapter = { ...currentDataAdapter }

/** Returns the adapter used by read-only page queries. */
export function getDataAdapter(): DataAdapter {
  return dataAdapter
}

/**
 * Allows an application host or a stable test to provide an explicit adapter.
 * The default remains the real FastAPI adapter unless VITE_DATA_MODE=mock.
 */
export function setDataAdapter(adapter: DataAdapter): void {
  Object.assign(dataAdapter, adapter)
  currentDataAdapter = dataAdapter
}

/** Restores the environment-selected adapter after a controlled override. */
export function resetDataAdapter(environment: ClientEnvironment = import.meta.env): void {
  Object.assign(dataAdapter, createDataAdapter(environment))
  currentDataAdapter = dataAdapter
}
