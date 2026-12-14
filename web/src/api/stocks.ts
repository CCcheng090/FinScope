import { deleteJson, getJson, postJson } from './client'
import type { DailyBarRange, DailyBarSeries, HotStocksResult, IntradayBarSeries, IntradayPeriod, ScreenerPage, ScreenerScope, ScreenerSort, ScreenerStyle, StockItem, StockList, Workbench } from '../types/api'
import { isDailyBarSeries, isHotStocksResult, isIntradayBarSeries, isScreenerPage, isStockList, isWorkbench } from './parsers'

export interface ScreenerQueryParams {
  scope?: ScreenerScope
  q?: string
  industry?: string
  rating?: string
  minScore?: number
  excludeHardRisk?: boolean
  sort?: ScreenerSort
  style?: ScreenerStyle
  page?: number
  pageSize?: number
}

export function getStockScreener(params: ScreenerQueryParams = {}, signal?: AbortSignal): Promise<ScreenerPage> {
  const qs = new URLSearchParams()
  if (params.scope) qs.set('scope', params.scope)
  if (params.q && params.q.trim()) qs.set('q', params.q.trim())
  if (params.industry) qs.set('industry', params.industry)
  if (params.rating) qs.set('rating', params.rating)
  if (params.minScore !== undefined) qs.set('min_score', String(params.minScore))
  if (params.excludeHardRisk) qs.set('exclude_hard_risk', 'true')
  if (params.sort) qs.set('sort', params.sort)
  if (params.style) qs.set('style', params.style)
  if (params.page) qs.set('page', String(params.page))
  if (params.pageSize) qs.set('page_size', String(params.pageSize))
  const suffix = qs.size ? `?${qs.toString()}` : ''
  return getJson(`/stocks/screener${suffix}`, isScreenerPage, signal)
}

export function getHotStocks(limit = 20, signal?: AbortSignal): Promise<HotStocksResult> {
  return getJson(`/stocks/hot?limit=${limit}`, isHotStocksResult, signal)
}

export function getStocks(query = '', enabled?: boolean, signal?: AbortSignal): Promise<StockList> {
  const params = new URLSearchParams()
  if (query) params.set('query', query)
  if (enabled !== undefined) params.set('enabled', String(enabled))
  const suffix = params.size ? `?${params.toString()}` : ''
  return getJson(`/stocks${suffix}`, isStockList, signal)
}

export function getWorkbench(tsCode: string, signal?: AbortSignal): Promise<Workbench> {
  return getJson(`/stocks/${encodeURIComponent(tsCode)}/workbench`, isWorkbench, signal)
}

export function getDailyBars(tsCode: string, range: DailyBarRange, signal?: AbortSignal): Promise<DailyBarSeries> {
  return getJson(`/stocks/${encodeURIComponent(tsCode)}/daily-bars?range=${range}`, isDailyBarSeries, signal)
}

export function getIntradayBars(tsCode: string, period: IntradayPeriod, sessionDate?: string, signal?: AbortSignal): Promise<IntradayBarSeries> {
  const params = new URLSearchParams({ period })
  if (sessionDate) params.set('session_date', sessionDate)
  return getJson(`/stocks/${encodeURIComponent(tsCode)}/intraday-bars?${params.toString()}`, isIntradayBarSeries, signal)
}

export function addWatchlistStock(stock: Pick<StockItem, 'ts_code' | 'name'>): Promise<StockItem> {
  return postJson('/stocks/watchlist', (value): value is StockItem => isStockList({ items: [value] }), stock)
}

export function removeWatchlistStock(tsCode: string): Promise<StockItem> {
  return deleteJson(`/stocks/${encodeURIComponent(tsCode)}/watchlist`, (value): value is StockItem => isStockList({ items: [value] }))
}
