import { getJson, postJson } from './client'
import { isActionOutcome, isMarketRankings } from './parsers'
import type { ActionOutcome, MarketRankings } from '../types/api'

export function getMarketRankings(signal?: AbortSignal): Promise<MarketRankings> {
  return getJson('/market-rankings', isMarketRankings, signal)
}

export function refreshMarketRankings(): Promise<ActionOutcome> {
  return postJson('/market-rankings/refresh', isActionOutcome)
}
