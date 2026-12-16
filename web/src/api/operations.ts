import { getJson, postJson } from './client'
import {
  isAgentStrategies,
  isConnectionTestResult,
  isHealth,
  isLatestCsi300RefreshResult,
  isLatestScan,
  isRuntimeConfig,
  isScoringStrategies,
  isShadowDiffResult,
  isWarmupStatus,
} from './parsers'
import type {
  AgentStrategies,
  AgentStrategyActivatePayload,
  AgentStrategyImportPayload,
  ConnectionTestResult,
  Health,
  JsonRecord,
  LLMConnectionTestPayload,
  LatestCsi300RefreshResult,
  LatestScanResult,
  RuntimeConfig,
  RuntimeConfigUpdate,
  ScoringStrategies,
  ShadowDiffResult,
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
export function getAgentStrategies(signal?: AbortSignal): Promise<AgentStrategies> { return getJson('/operations/agent-strategies', isAgentStrategies, signal) }
export function activateAgentStrategy(payload: AgentStrategyActivatePayload): Promise<AgentStrategies> { return postJson('/operations/agent-strategies/active', isAgentStrategies, payload) }
export function importAgentStrategy(payload: AgentStrategyImportPayload): Promise<AgentStrategies> { return postJson('/operations/agent-strategies/import', isAgentStrategies, payload) }
export function resetAgentStrategy(): Promise<AgentStrategies> { return postJson('/operations/agent-strategies/reset', isAgentStrategies, {}) }
export function getScoringStrategies(signal?: AbortSignal): Promise<ScoringStrategies> { return getJson('/operations/scoring-strategies', isScoringStrategies, signal) }
export function previewScoringShadowDiff(payload: { candidate_strategy_id?: string; candidate_spec?: JsonRecord; baseline_strategy_id?: string }): Promise<ShadowDiffResult> { return postJson('/operations/scoring-strategies/preview-diff', isShadowDiffResult, payload) }
export function activateScoringStrategy(strategy_id: string): Promise<ScoringStrategies> { return postJson('/operations/scoring-strategies/activate', isScoringStrategies, { strategy_id }) }
export function importScoringStrategy(payload: { strategy: JsonRecord; activate?: boolean }): Promise<ScoringStrategies> { return postJson('/operations/scoring-strategies/import', isScoringStrategies, payload) }
