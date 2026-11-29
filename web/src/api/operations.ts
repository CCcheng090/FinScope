import { getJson } from './client'
import { isHealth, isLatestCsi300RefreshResult, isLatestScan } from './parsers'
import type { Health, LatestCsi300RefreshResult, LatestScanResult } from '../types/api'

export function getHealth(signal?: AbortSignal): Promise<Health> { return getJson('/operations/health', isHealth, signal) }
export function getLatestScan(signal?: AbortSignal): Promise<LatestScanResult> { return getJson('/operations/scans/latest', isLatestScan, signal) }
export function getLatestCsi300Refresh(signal?: AbortSignal): Promise<LatestCsi300RefreshResult> { return getJson('/operations/csi300-refresh/latest', isLatestCsi300RefreshResult, signal) }
