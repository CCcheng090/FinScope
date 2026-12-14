import { getJson, postJson } from './client'
import {
  isConnectionTestResult,
  isHealth,
  isLatestCsi300RefreshResult,
  isLatestScan,
  isRuntimeConfig,
  isWarmupStatus,
} from './parsers'
import type {
  ConnectionTestResult,
  Health,
  LLMConnectionTestPayload,
  LatestCsi300RefreshResult,
  LatestScanResult,
  RuntimeConfig,
  RuntimeConfigUpdate,
  TushareConnectionTestPayload,
  WarmupStatus,
} from '../types/api'

export function getHealth(signal?: AbortSignal): Promise<Health> { return getJson('/operations/health', isHealth, signal) }
export function getLatestScan(signal?: AbortSignal): Promise<LatestScanResult> { return getJson('/operations/scans/latest', isLatestScan, signal) }
export function getLatestCsi300Refresh(signal?: AbortSignal): Promise<LatestCsi300RefreshResult> { return getJson('/operations/csi300-refresh/latest', isLatestCsi300RefreshResult, signal) }
export function getWarmupStatus(signal?: AbortSignal): Promise<WarmupStatus> { return getJson('/operations/warmup-status', isWarmupStatus, signal) }
export function getRuntimeConfig(signal?: AbortSignal): Promise<RuntimeConfig> { return getJson('/operations/runtime-config', isRuntimeConfig, signal) }
export function updateRuntimeConfig(payload: RuntimeConfigUpdate): Promise<RuntimeConfig> { return postJson('/operations/runtime-config', isRuntimeConfig, payload) }
export function testLlmConnection(payload?: LLMConnectionTestPayload): Promise<ConnectionTestResult> { return postJson('/operations/runtime-config/test-llm', isConnectionTestResult, payload ?? {}) }
export function testTushareConnection(payload?: TushareConnectionTestPayload): Promise<ConnectionTestResult> { return postJson('/operations/runtime-config/test-tushare', isConnectionTestResult, payload ?? {}) }
