import { postJson } from './client'
import { isActionOutcome, isNotificationReadAll } from './parsers'
import type { ActionOutcome, NotificationReadAll } from '../types/api'
import type { IntradayPeriod } from '../types/api'

export function runCacheScan(): Promise<ActionOutcome> { return postJson('/scans/cache', isActionOutcome) }
export function recomputeCacheScores(): Promise<ActionOutcome> { return postJson('/scans/cache/recompute', isActionOutcome) }
export function refreshStock(tsCode: string): Promise<ActionOutcome> { return postJson(`/stocks/${encodeURIComponent(tsCode)}/refresh`, isActionOutcome) }
export function refreshIntradayBars(tsCode: string, period: IntradayPeriod, sessionDate?: string): Promise<ActionOutcome> {
  const params = new URLSearchParams({ period })
  if (sessionDate) params.set('session_date', sessionDate)
  return postJson(`/stocks/${encodeURIComponent(tsCode)}/intraday-bars/refresh?${params.toString()}`, isActionOutcome)
}
export function generateResearch(tsCode: string): Promise<ActionOutcome> { return postJson(`/stocks/${encodeURIComponent(tsCode)}/research-runs`, isActionOutcome) }
export function generateResearchAsync(tsCode: string): Promise<ActionOutcome> { return postJson(`/stocks/${encodeURIComponent(tsCode)}/research-runs?async_mode=true`, isActionOutcome) }
export function triggerWarmup(force = false): Promise<ActionOutcome> { return postJson(`/operations/warmup${force ? '?force=true' : ''}`, isActionOutcome) }
export function markAllNotificationsRead(): Promise<NotificationReadAll> { return postJson('/notifications/read-all', isNotificationReadAll) }
export function startCsi300Refresh(): Promise<ActionOutcome> { return postJson('/scans/csi300/refresh', isActionOutcome) }
export function resumeCsi300Refresh(runId: string): Promise<ActionOutcome> { return postJson(`/scans/csi300/refresh/${encodeURIComponent(runId)}/resume`, isActionOutcome) }
export function stopCsi300Refresh(runId: string): Promise<ActionOutcome> { return postJson(`/scans/csi300/refresh/${encodeURIComponent(runId)}/stop`, isActionOutcome) }
