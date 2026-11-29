import { deleteJson, getJson, postJson } from './client'
import type { DailyBarRange, DailyBarSeries, IntradayBarSeries, IntradayPeriod, StockItem, StockList, Workbench } from '../types/api'
import { isDailyBarSeries, isIntradayBarSeries, isStockList, isWorkbench } from './parsers'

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
