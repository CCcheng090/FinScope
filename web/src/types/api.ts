export interface ApiError {
  code: string
  message: string
}

export interface ApiEnvelope<T> {
  data: T | null
  error: ApiError | null
}

export interface ActionOutcome { operation: string; status: string; error_code: string | null; details: JsonRecord }
export interface NotificationRead { notification_id: string; changed: boolean }
export interface NotificationReadAll { changed_count: number }
export interface NotificationItem { notification_id: string; ts_code: string; category: string; title: string; body: string; created_at: string; read_at: string | null }
export interface NotificationList { items: NotificationItem[] }
export interface StockItem { ts_code: string; name: string; enabled: boolean }
export interface StockList { items: StockItem[] }
export type MarketRankingType = 'gainers' | 'losers' | 'volume' | 'amount'
export interface MarketRankingItem {
  rank: number
  ts_code: string
  name: string
  industry_name?: string | null
  industry_source?: string | null
  industry_checked_at?: string | null
  latest_price: number
  change_percent: number
  volume: number
  amount: number
  as_of: string
}
export interface MarketRankings { state: string; source: string; checked_at: string | null; error_code: string | null; items: Record<MarketRankingType, MarketRankingItem[]> }
export interface Health { schema_ready: boolean; daily_bar_count: number; latest_cache_at: string | null; latest_scheduled_scan: JsonRecord | null; state: string; app_version: string }
export interface LatestScanResult { latest_scheduled_scan: JsonRecord | null }

export type Csi300RefreshStatus = 'queued' | 'running' | 'stopped' | 'partial' | 'completed' | 'failed'

export interface Csi300RefreshRun {
  run_id: string
  status: Csi300RefreshStatus
  total_count: number
  succeeded_count: number
  partial_count: number
  failed_count: number
  skipped_count: number
  created_at: string
  started_at: string | null
  completed_at: string | null
  updated_at: string
  error_code: string | null
}

export interface LatestCsi300RefreshResult { latest_csi300_refresh: Csi300RefreshRun | null }

export interface OverviewCandidate {
  ts_code: string
  name: string
  rating: string
  score: number
  coverage_rate: number
  hard_risk_triggered: boolean
  risk_penalty: number
  risk_status: CandidateRiskStatus
  reason: string
  as_of: string
  data_gaps: string[]
}

export interface CandidateRiskStatus {
  label: string
  tone: 'positive' | 'watch' | 'risk' | 'info' | 'uncovered' | 'neutral'
  qualified_wording: string
}

export interface ScheduledScan {
  status: string
  completed_at?: string | null
  reason_code?: string | null
  scanned_count?: number
  candidate_count?: number
  notification_count?: number
}

export interface Overview {
  scan_scope: string
  csi300_scan: { status: string; member_count: number; cached_count: number; checked_at: string | null; as_of: string | null; error_code: string | null }
  latest_scheduled_scan: ScheduledScan | null
  candidates: OverviewCandidate[]
  csi300_candidates: OverviewCandidate[]
  unread_notifications: { count: number }
}

export type JsonRecord = Record<string, unknown>

export interface Availability<T = JsonRecord> {
  state: string
  data: T | null
  gaps?: string[]
}

export interface CachedBar {
  traded_at: string
  open: number
  high: number
  low: number
  close: number
  volume: number
  ma5: number | null
  ma20: number | null
  ma60: number | null
  source_id: string
}

export type DailyBarRange = '1m' | '3m' | '6m' | '1y' | 'all'

export interface DailyBarSeries {
  ts_code: string
  requested_range: DailyBarRange
  state: string
  available_from: string | null
  available_to: string | null
  total_count: number
  bars: CachedBar[]
}

export type IntradayPeriod = '1' | '5' | '15' | '30' | '60'
export interface CachedIntradayBar {
  traded_at: string
  open: number
  high: number
  low: number
  close: number
  volume: number
  source_id: string
}
export interface IntradayBarSeries {
  ts_code: string
  period: IntradayPeriod
  session_date: string
  state: string
  checked_at: string | null
  as_of: string | null
  error_code: string | null
  bars: CachedIntradayBar[]
}

export interface Workbench {
  identity: { ts_code: string; name: string; enabled: boolean }
  market: { state: string; latest_data_at: string | null; bars: CachedBar[] }
  scorecard: Availability<JsonRecord>
  risk: JsonRecord
  financial: Availability<JsonRecord>
  industry: Availability<JsonRecord>
  valuation: Availability<JsonRecord>
  verified_events: { state: string; items: JsonRecord[] }
  source_statuses: { state: string; items: JsonRecord[] }
  sources: { state: string; items: Source[] }
  provenance: { state: string; missing_source_ids: string[] }
}

export interface Source {
  source_id: string
  source_type: string
  title: string
  published_at: string
  excerpt: string
  url?: string | null
}

export interface ResearchRunListItem {
  run_id: string
  ts_code: string
  name: string
  model_name: string
  prompt_version: string
  created_at: string
  snapshot_state: string
}

export interface ResearchRunDeletion { run_id: string; deleted: boolean }

export type ScreenerScope = 'all' | 'watchlist' | 'csi300' | 'high_score' | 'risk' | 'hot'
export type ScreenerSort = 'score_desc' | 'change_desc' | 'amount_desc' | 'hot_asc' | 'coverage_desc'
export type ScreenerStyle = 'balanced' | 'momentum' | 'value'

export interface ScreenerItem {
  ts_code: string
  name: string
  industry_name: string | null
  latest_price: number | null
  change_percent: number | null
  turnover_rate: number | null
  volume: number | null
  amount: number | null
  pe_ttm: number | null
  pb: number | null
  hot_rank: number | null
  is_csi300: boolean
  in_watchlist: boolean
  score: number | null
  rating: string | null
  coverage_rate: number | null
  hard_risk_triggered: boolean
  risk_penalty: number
  risk_status: CandidateRiskStatus
  reason: string
  data_gaps: string[]
  as_of: string | null
  technical_score?: number | null
  fundamental_score?: number | null
  valuation_score?: number | null
  technical_rating?: string | null
}

export interface ScreenerSummary {
  total_count: number
  scored_count: number
  eligible_count: number
  strong_count: number
  hard_risk_count: number
  watchlist_count: number
  csi300_count: number
  latest_as_of: string | null
}

export interface ScreenerPage {
  items: ScreenerItem[]
  total: number
  page: number
  page_size: number
  style?: ScreenerStyle
  industries: string[]
  summary: ScreenerSummary
}

export type HotStockCategory = 'popularity' | 'amount' | 'gainers' | 'high_score'

export interface HotStockItem {
  category: HotStockCategory
  rank: number
  ts_code: string
  name: string
  industry_name: string | null
  latest_price: number | null
  change_percent: number | null
  amount: number | null
  score: number | null
  rating: string | null
  hard_risk_triggered: boolean
  risk_label: string | null
  risk_tone: string | null
  as_of: string
}

export interface HotStocksResult {
  items: Record<HotStockCategory, HotStockItem[]>
}

export type WarmupState = 'idle' | 'syncing' | 'ready' | 'offline_cached' | 'failed'

export interface WarmupStatus {
  state: WarmupState
  stage: string
  stage_label: string
  progress_percent: number
  data_as_of: string | null
  covered_count: number
  total_count: number
  scored_count: number
  started_at: string | null
  completed_at: string | null
  updated_at: string | null
  error_code: string | null
}

export interface ResearchJob {
  job_id: string
  ts_code: string
  name: string
  status: 'queued' | 'running' | 'succeeded' | 'failed'
  stage: string
  run_id: string | null
  notification_id: string | null
  error_code: string | null
  created_at: string
  started_at: string | null
  completed_at: string | null
  updated_at: string
}

export interface ResearchJobList {
  items: ResearchJob[]
}

export interface Assessment {
  agent_name: string
  stance: string
  summary: string
  claims: string[]
  claim_evidence?: ClaimEvidence[]
  evidence_ids: string[]
  uncertainties: string[]
  confidence: number
}

export interface ClaimEvidence {
  claim_id?: string | null
  claim: string
  evidence_ids: string[]
  upstream_claim_ids?: string[]
}

export interface FrozenSnapshot {
  version: string
  scorecard_id: string
  scorecard: JsonRecord
  sources: Record<string, Source>
  resolved_source_ids: string[]
  unresolved_source_ids: string[]
  data_gaps: string[]
}

export interface ResearchRunDetail extends ResearchRunListItem {
  scorecard_id: string | null
  brief: {
    final_summary: string
    risk_level: string
    evidence_completeness: number
    action: string
    generated_at: string
    disclaimer: string
    event: JsonRecord
    assessments: Assessment[]
  }
  snapshot: FrozenSnapshot | null
}

export type CredentialSource = 'saved' | 'env' | 'unset'

export interface LLMProviderPreset {
  id: string
  label: string
  base_url: string
  default_model: string
  models: string[]
}

export interface RuntimeConfig {
  llm_enabled: boolean
  llm_base_url: string
  llm_model: string
  has_llm_api_key: boolean
  llm_api_key_masked: string | null
  llm_api_key_source: CredentialSource
  llm_timeout_seconds: number
  llm_max_tokens: number
  has_tushare_token: boolean
  tushare_token_masked: string | null
  tushare_token_source: CredentialSource
  updated_at: string | null
  presets: LLMProviderPreset[]
}

export interface RuntimeConfigUpdate {
  llm_enabled?: boolean
  llm_base_url?: string
  llm_model?: string
  llm_api_key?: string
  clear_llm_api_key?: boolean
  llm_timeout_seconds?: number
  llm_max_tokens?: number
  tushare_token?: string
  clear_tushare_token?: boolean
}

export interface LLMConnectionTestPayload {
  llm_base_url?: string
  llm_model?: string
  llm_api_key?: string
  llm_timeout_seconds?: number
}

export interface TushareConnectionTestPayload {
  tushare_token?: string
}

export interface ConnectionTestResult {
  ok: boolean
  target: 'llm' | 'tushare'
  provider_url: string
  model: string | null
  latency_ms: number
  message: string
  error_code: string | null
}
