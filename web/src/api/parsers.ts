import type { ActionOutcome, AgentStrategies, ConnectionTestResult, Csi300RefreshRun, DailyBarRange, DailyBarSeries, Health, HotStockItem, HotStocksResult, IntradayBarSeries, IntradayPeriod, LLMProviderPreset, LatestCsi300RefreshResult, LatestScanResult, MarketRankingItem, MarketRankings, NotificationList, NotificationRead, Overview, ResearchJob, ResearchJobList, ResearchRunDeletion, ResearchRunDetail, ResearchRunListItem, RuntimeConfig, ScoringStrategies, ScreenerItem, ScreenerPage, Source, StockList, WarmupStatus, Workbench } from '../types/api'

type JsonRecord = Record<string, unknown>

function isRecord(value: unknown): value is JsonRecord { return typeof value === 'object' && value !== null && !Array.isArray(value) }
function isString(value: unknown): value is string { return typeof value === 'string' }
function isNumber(value: unknown): value is number { return typeof value === 'number' && Number.isFinite(value) }
function isBoolean(value: unknown): value is boolean { return typeof value === 'boolean' }
function isStringArray(value: unknown): value is string[] { return Array.isArray(value) && value.every(isString) }
function has(record: JsonRecord, key: string, predicate: (value: unknown) => boolean): boolean { return predicate(record[key]) }
function isNullableString(value: unknown): boolean { return value === null || isString(value) }
function isNullableNumber(value: unknown): boolean { return value === null || isNumber(value) }
function isJsonRecordOrNull(value: unknown): boolean { return value === null || isRecord(value) }
const statusTones = new Set(['positive', 'watch', 'risk', 'info', 'uncovered', 'neutral'])

function isSource(value: unknown): value is Source {
  return isRecord(value) && has(value, 'source_id', isString) && has(value, 'source_type', isString) && has(value, 'title', isString) && has(value, 'published_at', isString) && has(value, 'excerpt', isString) && optional(value, 'url', isNullableString)
}

function isAvailability(value: unknown): boolean {
  return isRecord(value) && has(value, 'state', isString) && has(value, 'data', isJsonRecordOrNull)
}

function isOverviewCandidate(candidate: unknown): boolean {
  return isRecord(candidate)
    && has(candidate, 'ts_code', isString) && has(candidate, 'name', isString) && has(candidate, 'rating', isString) && has(candidate, 'score', isNumber) && has(candidate, 'coverage_rate', isNumber) && has(candidate, 'hard_risk_triggered', isBoolean) && has(candidate, 'risk_penalty', isNumber) && has(candidate, 'reason', isString) && has(candidate, 'as_of', isString) && has(candidate, 'data_gaps', isStringArray)
    && isRecord(candidate.risk_status)
    && has(candidate.risk_status, 'label', isString) && has(candidate.risk_status, 'tone', (tone) => isString(tone) && statusTones.has(tone)) && has(candidate.risk_status, 'qualified_wording', isString)
}

export function isOverview(value: unknown): value is Overview {
  if (!isRecord(value) || !has(value, 'scan_scope', isString) || !isRecord(value.csi300_scan) || !has(value.csi300_scan, 'status', isString) || !has(value.csi300_scan, 'member_count', isNumber) || !has(value.csi300_scan, 'cached_count', isNumber) || !has(value.csi300_scan, 'checked_at', isNullableString) || !has(value.csi300_scan, 'as_of', isNullableString) || !has(value.csi300_scan, 'error_code', isNullableString) || !isRecord(value.unread_notifications) || !has(value.unread_notifications, 'count', isNumber) || !Array.isArray(value.candidates) || !Array.isArray(value.csi300_candidates)) return false
  if (value.latest_scheduled_scan !== null && (!isRecord(value.latest_scheduled_scan) || !has(value.latest_scheduled_scan, 'status', isString) || !optional(value.latest_scheduled_scan, 'completed_at', isNullableString) || !optional(value.latest_scheduled_scan, 'reason_code', isNullableString) || !optional(value.latest_scheduled_scan, 'scanned_count', isNumber) || !optional(value.latest_scheduled_scan, 'candidate_count', isNumber) || !optional(value.latest_scheduled_scan, 'notification_count', isNumber))) return false
  return value.candidates.every(isOverviewCandidate) && value.csi300_candidates.every(isOverviewCandidate)
}

function optional(record: JsonRecord, key: string, predicate: (value: unknown) => boolean): boolean {
  return record[key] === undefined || predicate(record[key])
}

export function isActionOutcome(value: unknown): value is ActionOutcome { return isRecord(value) && has(value, 'operation', isString) && has(value, 'status', isString) && isNullableString(value.error_code) && isRecord(value.details) }
export function isNotificationRead(value: unknown): value is NotificationRead { return isRecord(value) && has(value, 'notification_id', isString) && has(value, 'changed', isBoolean) }
export function isNotificationReadAll(value: unknown): value is { changed_count: number } { return isRecord(value) && has(value, 'changed_count', isNumber) }
export function isNotifications(value: unknown): value is NotificationList { return isRecord(value) && Array.isArray(value.items) && value.items.every((item) => isRecord(item) && has(item, 'notification_id', isString) && has(item, 'ts_code', isString) && has(item, 'category', isString) && has(item, 'title', isString) && has(item, 'body', isString) && has(item, 'created_at', isString) && isNullableString(item.read_at)) }
export function isStockList(value: unknown): value is StockList { return isRecord(value) && Array.isArray(value.items) && value.items.every((item) => isRecord(item) && has(item, 'ts_code', isString) && has(item, 'name', isString) && has(item, 'enabled', isBoolean)) }
function isMarketRankingItem(value: unknown): value is MarketRankingItem {
  return isRecord(value) && has(value, 'rank', isNumber) && has(value, 'ts_code', isString)
    && has(value, 'name', isString) && optional(value, 'industry_name', isNullableString)
    && optional(value, 'industry_source', isNullableString)
    && optional(value, 'industry_checked_at', isNullableString)
    && has(value, 'latest_price', isNumber) && has(value, 'change_percent', isNumber)
    && has(value, 'volume', isNumber) && has(value, 'amount', isNumber) && has(value, 'as_of', isString)
}
export function isMarketRankings(value: unknown): value is MarketRankings {
  if (!isRecord(value) || !has(value, 'state', isString) || !has(value, 'source', isString) || !isNullableString(value.checked_at) || !isNullableString(value.error_code)) return false
  const items = value.items
  if (!isRecord(items)) return false
  return ['gainers', 'losers', 'volume', 'amount'].every((key) => Array.isArray(items[key]) && items[key].every(isMarketRankingItem))
}
export function isHealth(value: unknown): value is Health { return isRecord(value) && has(value, 'schema_ready', isBoolean) && has(value, 'daily_bar_count', isNumber) && isNullableString(value.latest_cache_at) && (value.latest_scheduled_scan === null || isRecord(value.latest_scheduled_scan)) && has(value, 'state', isString) && has(value, 'app_version', isString) }
export function isLatestScan(value: unknown): value is LatestScanResult { return isRecord(value) && (value.latest_scheduled_scan === null || isRecord(value.latest_scheduled_scan)) }

const csi300RefreshStatuses = new Set(['queued', 'running', 'stopped', 'partial', 'completed', 'failed'])

export function isCsi300RefreshRun(value: unknown): value is Csi300RefreshRun {
  return isRecord(value)
    && has(value, 'run_id', isString)
    && has(value, 'status', (status) => isString(status) && csi300RefreshStatuses.has(status))
    && has(value, 'total_count', isNumber)
    && has(value, 'succeeded_count', isNumber)
    && has(value, 'partial_count', isNumber)
    && has(value, 'failed_count', isNumber)
    && has(value, 'skipped_count', isNumber)
    && has(value, 'created_at', isString)
    && has(value, 'started_at', isNullableString)
    && has(value, 'completed_at', isNullableString)
    && has(value, 'updated_at', isString)
    && has(value, 'error_code', isNullableString)
}

export function isLatestCsi300RefreshResult(value: unknown): value is LatestCsi300RefreshResult {
  return isRecord(value) && (value.latest_csi300_refresh === null || isCsi300RefreshRun(value.latest_csi300_refresh))
}

function isNullableBoolean(value: unknown): boolean { return value === null || isBoolean(value) }

function isWorkbenchTradingProfile(value: unknown): boolean {
  return value === null || (
    isRecord(value)
    && has(value, 'bar_count', isNumber)
    && optional(value, 'latest_close', isNullableNumber)
    && optional(value, 'avg_amount_20d_yuan', isNullableNumber)
    && optional(value, 'low_liquidity_2e', isNullableBoolean)
    && optional(value, 'chg_5d_pct', isNullableNumber)
    && has(value, 'zone_window_bars', isNumber)
    && optional(value, 'zone_120d', isNullableNumber)
    && optional(value, 'chase_high_warning', isNullableBoolean)
    && has(value, 'risk_window_bars', isNumber)
    && optional(value, 'ann_vol_pct', isNullableNumber)
    && optional(value, 'max_drawdown_pct', isNullableNumber)
    && optional(value, 'worst_5d_pct', isNullableNumber)
    && optional(value, 'worst_20d_pct', isNullableNumber)
    && optional(value, 'next_limit_up', isNullableNumber)
    && optional(value, 'next_limit_down', isNullableNumber)
    && optional(value, 'limit_ratio', isNullableNumber)
  )
}

function isWorkbenchRecentBrief(value: unknown): boolean {
  return isRecord(value)
    && has(value, 'run_id', isString)
    && has(value, 'model_name', isString)
    && has(value, 'prompt_version', isString)
    && has(value, 'created_at', isString)
    && has(value, 'snapshot_state', isString)
    && optional(value, 'risk_level', isNullableString)
    && has(value, 'final_summary', isString)
    && optional(value, 'debate_complete', isNullableBoolean)
    && optional(value, 'debate_integrity_note', isNullableString)
    && optional(value, 'verdict_winner', isNullableString)
    && optional(value, 'verdict_conviction', isNullableString)
    && optional(value, 'debate_rounds_completed', isNullableNumber)
}

export function isWorkbench(value: unknown): value is Workbench {
  if (!isRecord(value) || !isRecord(value.identity) || !has(value.identity, 'ts_code', isString) || !has(value.identity, 'name', isString) || !has(value.identity, 'enabled', isBoolean) || !isRecord(value.market) || !has(value.market, 'state', isString) || !isNullableString(value.market.latest_data_at) || !Array.isArray(value.market.bars)) return false
  const barsValid = value.market.bars.every((bar) => isRecord(bar) && has(bar, 'traded_at', isString) && has(bar, 'open', isNumber) && has(bar, 'high', isNumber) && has(bar, 'low', isNumber) && has(bar, 'close', isNumber) && has(bar, 'volume', isNumber) && has(bar, 'source_id', isString) && [bar.ma5, bar.ma20, bar.ma60].every((item) => item === null || isNumber(item)))
  if (!barsValid || !isAvailability(value.scorecard) || !isRecord(value.risk) || !isAvailability(value.financial) || !isAvailability(value.industry) || !isAvailability(value.valuation) || !isRecord(value.verified_events) || !has(value.verified_events, 'state', isString) || !Array.isArray(value.verified_events.items) || !isRecord(value.source_statuses) || !has(value.source_statuses, 'state', isString) || !Array.isArray(value.source_statuses.items) || !isRecord(value.sources) || !has(value.sources, 'state', isString) || !Array.isArray(value.sources.items) || !isRecord(value.provenance) || !has(value.provenance, 'state', isString) || !has(value.provenance, 'missing_source_ids', isStringArray)) return false
  if (!optional(value, 'trading_profile', isWorkbenchTradingProfile)) return false
  if (!optional(value, 'recent_briefs', (items) => Array.isArray(items) && items.every(isWorkbenchRecentBrief))) return false
  return value.source_statuses.items.every((item) => isRecord(item) && has(item, 'ts_code', isString) && has(item, 'domain', isString) && has(item, 'availability', isString) && has(item, 'checked_at', isString) && isNullableString(item.as_of) && has(item, 'source_ids', isStringArray) && (item.error_code === null || isString(item.error_code))) && value.sources.items.every(isSource)
}

export function isDailyBarSeries(value: unknown): value is DailyBarSeries {
  if (!isRecord(value) || !has(value, 'ts_code', isString) || !has(value, 'requested_range', (range) => isString(range) && new Set<DailyBarRange>(['1m', '3m', '6m', '1y', 'all']).has(range as DailyBarRange)) || !has(value, 'state', isString) || !isNullableString(value.available_from) || !isNullableString(value.available_to) || !has(value, 'total_count', isNumber) || !Array.isArray(value.bars)) return false
  return value.bars.every((bar) => isRecord(bar) && has(bar, 'traded_at', isString) && has(bar, 'open', isNumber) && has(bar, 'high', isNumber) && has(bar, 'low', isNumber) && has(bar, 'close', isNumber) && has(bar, 'volume', isNumber) && has(bar, 'source_id', isString) && [bar.ma5, bar.ma20, bar.ma60].every((item) => item === null || isNumber(item)))
}

export function isIntradayBarSeries(value: unknown): value is IntradayBarSeries {
  if (!isRecord(value) || !has(value, 'ts_code', isString) || !has(value, 'period', (period) => isString(period) && new Set<IntradayPeriod>(['1', '5', '15', '30', '60']).has(period as IntradayPeriod)) || !has(value, 'session_date', isString) || !has(value, 'state', isString) || !isNullableString(value.checked_at) || !isNullableString(value.as_of) || !isNullableString(value.error_code) || !Array.isArray(value.bars)) return false
  return value.bars.every((bar) => isRecord(bar) && has(bar, 'traded_at', isString) && has(bar, 'open', isNumber) && has(bar, 'high', isNumber) && has(bar, 'low', isNumber) && has(bar, 'close', isNumber) && has(bar, 'volume', isNumber) && has(bar, 'source_id', isString))
}

function isResearchRunListItem(value: unknown): value is ResearchRunListItem {
  return isRecord(value) && has(value, 'run_id', isString) && has(value, 'ts_code', isString) && has(value, 'name', isString) && has(value, 'model_name', isString) && has(value, 'prompt_version', isString) && has(value, 'created_at', isString) && has(value, 'snapshot_state', isString)
}

export function isResearchRunList(value: unknown): value is { items: ResearchRunListItem[] } {
  return isRecord(value) && Array.isArray(value.items) && value.items.every(isResearchRunListItem)
}

export function isResearchRunDeletion(value: unknown): value is ResearchRunDeletion {
  return isRecord(value) && has(value, 'run_id', isString) && has(value, 'deleted', isBoolean)
}

function isBoundedString(maxLen: number) {
  return (value: unknown): value is string =>
    typeof value === 'string' && value.trim().length > 0 && Array.from(value).length <= maxLen
}

function isBoundedStringArray(maxItems: number) {
  return (value: unknown): value is string[] =>
    isStringArray(value) && value.length <= maxItems
}

function isBriefScenario(value: unknown): boolean {
  return isRecord(value)
    && has(value, 'label', isBoundedString(60))
    && has(value, 'condition', isBoundedString(240))
    && has(value, 'implication', isBoundedString(240))
    && has(value, 'watch_metric', isBoundedString(160))
}

function isExecutiveBrief(value: unknown): boolean {
  return value === null || (
    isRecord(value)
    && has(value, 'headline', isBoundedString(120))
    && has(value, 'verdict_tag', isBoundedString(40))
    && has(value, 'core_thesis', isBoundedString(1500))
    && has(value, 'key_drivers', isBoundedStringArray(5))
    && has(value, 'key_risks', isBoundedStringArray(5))
    && Array.isArray(value.scenarios)
    && value.scenarios.length <= 3
    && value.scenarios.every(isBriefScenario)
    && has(value, 'watch_checklist', isBoundedStringArray(5))
    && optional(value, 'coverage_note', (item) => item === null || (isString(item) && Array.from(item).length <= 300))
  )
}

const agentOutcomes = new Set(['ok', 'abstained', 'no_upstream', 'invalid_output'])
const debateStopDetails = new Set([
  'invalid_output', 'missing_node', 'no_upstream', 'abstained', 'conceded', 'no_new_evidence', 'max_rounds',
])
const debateStoppedReasons = new Set(['max_rounds', 'converged', 'insufficient_upstream'])
const debateIssueVerdicts = new Set(['bull_stronger', 'bear_stronger', 'balanced', 'insufficient_evidence'])

function isDebateIssueVerdict(value: unknown): boolean {
  return isRecord(value)
    && has(value, 'topic', isString)
    && has(value, 'bull_claim_ids', isStringArray)
    && has(value, 'bear_claim_ids', isStringArray)
    && has(value, 'evidence_assessment', isString)
    && has(value, 'verdict', (item) => isString(item) && debateIssueVerdicts.has(item))
    && has(value, 'resolution_condition', isString)
}

function isDebateVerdict(value: unknown): boolean {
  return value === null || (
    isRecord(value)
    && has(value, 'rounds_completed', isNumber)
    && has(value, 'stopped_reason', (item) => isString(item) && debateStoppedReasons.has(item))
    && optional(value, 'debate_complete', isNullableBoolean)
    && optional(value, 'stop_detail', (item) => item === null || (isString(item) && debateStopDetails.has(item)))
    && optional(value, 'affected_roles', isStringArray)
    && optional(value, 'last_complete_round', isNullableNumber)
    && optional(value, 'restricted_issue_count', isNullableNumber)
    && has(value, 'consensus_points', isStringArray)
    && Array.isArray(value.issues)
    && value.issues.every(isDebateIssueVerdict)
    && has(value, 'key_watch_triggers', isStringArray)
  )
}

export function isResearchRunDetail(value: unknown): value is ResearchRunDetail {
  if (!isResearchRunListItem(value) || !isRecord(value) || !(value.scorecard_id === null || isString(value.scorecard_id)) || !isRecord(value.brief) || !has(value.brief, 'final_summary', isString) || !has(value.brief, 'risk_level', isString) || !has(value.brief, 'evidence_completeness', isNumber) || !has(value.brief, 'action', isString) || !has(value.brief, 'generated_at', isString) || !has(value.brief, 'disclaimer', isString) || !isRecord(value.brief.event) || !Array.isArray(value.brief.assessments)) return false
  if (!optional(value.brief, 'executive_brief', isExecutiveBrief)) return false
  if (!optional(value.brief, 'debate_verdict', isDebateVerdict)) return false
  const assessmentsValid = value.brief.assessments.every((item) =>
    isRecord(item)
    && has(item, 'agent_name', isString)
    && has(item, 'stance', isString)
    && has(item, 'summary', isString)
    && has(item, 'claims', isStringArray)
    && has(item, 'evidence_ids', isStringArray)
    && has(item, 'uncertainties', isStringArray)
    && has(item, 'confidence', isNumber)
    && optional(item, 'outcome', (v) => v === null || (isString(v) && agentOutcomes.has(v)))
    && optional(item, 'validation_code', isNullableString),
  )
  if (!assessmentsValid) return false
  if (value.snapshot === null) return true
  return isRecord(value.snapshot) && has(value.snapshot, 'version', isString) && has(value.snapshot, 'scorecard_id', isString) && isRecord(value.snapshot.scorecard) && isRecord(value.snapshot.sources) && Object.values(value.snapshot.sources).every(isSource) && has(value.snapshot, 'resolved_source_ids', isStringArray) && has(value.snapshot, 'unresolved_source_ids', isStringArray) && has(value.snapshot, 'data_gaps', isStringArray)
}

function isScreenerItem(value: unknown): value is ScreenerItem {
  return isRecord(value)
    && has(value, 'ts_code', isString)
    && has(value, 'name', isString)
    && optional(value, 'industry_name', isNullableString)
    && optional(value, 'latest_price', isNullableNumber)
    && optional(value, 'change_percent', isNullableNumber)
    && optional(value, 'turnover_rate', isNullableNumber)
    && optional(value, 'volume', isNullableNumber)
    && optional(value, 'amount', isNullableNumber)
    && optional(value, 'pe_ttm', isNullableNumber)
    && optional(value, 'pb', isNullableNumber)
    && optional(value, 'hot_rank', isNullableNumber)
    && has(value, 'is_csi300', isBoolean)
    && has(value, 'in_watchlist', isBoolean)
    && optional(value, 'score', isNullableNumber)
    && optional(value, 'rating', isNullableString)
    && optional(value, 'coverage_rate', isNullableNumber)
    && has(value, 'hard_risk_triggered', isBoolean)
    && has(value, 'risk_penalty', isNumber)
    && has(value, 'reason', isString)
    && has(value, 'data_gaps', isStringArray)
    && optional(value, 'as_of', isNullableString)
    && optional(value, 'technical_score', isNullableNumber)
    && optional(value, 'fundamental_score', isNullableNumber)
    && optional(value, 'valuation_score', isNullableNumber)
    && optional(value, 'technical_rating', isNullableString)
    && isRecord(value.risk_status)
    && has(value.risk_status, 'label', isString)
    && has(value.risk_status, 'tone', (tone) => isString(tone) && statusTones.has(tone))
    && has(value.risk_status, 'qualified_wording', isString)
}

const screenerStyles = new Set(['balanced', 'momentum', 'value'])

export function isScreenerPage(value: unknown): value is ScreenerPage {
  if (!isRecord(value) || !Array.isArray(value.items) || !has(value, 'total', isNumber) || !has(value, 'page', isNumber) || !has(value, 'page_size', isNumber) || !has(value, 'industries', isStringArray) || !isRecord(value.summary)) return false
  if (value.style !== undefined && (!isString(value.style) || !screenerStyles.has(value.style))) return false
  const s = value.summary
  const summaryOk = has(s, 'total_count', isNumber) && has(s, 'scored_count', isNumber) && has(s, 'eligible_count', isNumber) && has(s, 'strong_count', isNumber) && has(s, 'hard_risk_count', isNumber) && has(s, 'watchlist_count', isNumber) && has(s, 'csi300_count', isNumber) && optional(s, 'latest_as_of', isNullableString)
  return summaryOk && value.items.every(isScreenerItem)
}

function isHotStockItem(value: unknown): value is HotStockItem {
  return isRecord(value)
    && has(value, 'category', isString)
    && has(value, 'rank', isNumber)
    && has(value, 'ts_code', isString)
    && has(value, 'name', isString)
    && optional(value, 'industry_name', isNullableString)
    && optional(value, 'latest_price', isNullableNumber)
    && optional(value, 'change_percent', isNullableNumber)
    && optional(value, 'amount', isNullableNumber)
    && optional(value, 'score', isNullableNumber)
    && optional(value, 'rating', isNullableString)
    && has(value, 'hard_risk_triggered', isBoolean)
    && optional(value, 'risk_label', isNullableString)
    && optional(value, 'risk_tone', isNullableString)
    && has(value, 'as_of', isString)
}

export function isHotStocksResult(value: unknown): value is HotStocksResult {
  if (!isRecord(value) || !isRecord(value.items)) return false
  const items = value.items
  return ['popularity', 'amount', 'gainers', 'high_score'].every(
    (key) => Array.isArray(items[key]) && items[key].every(isHotStockItem),
  )
}

const warmupStates = new Set(['idle', 'syncing', 'ready', 'offline_cached', 'failed'])

export function isWarmupStatus(value: unknown): value is WarmupStatus {
  return isRecord(value)
    && has(value, 'state', (s) => isString(s) && warmupStates.has(s))
    && has(value, 'stage', isString)
    && has(value, 'stage_label', isString)
    && has(value, 'progress_percent', isNumber)
    && optional(value, 'data_as_of', isNullableString)
    && has(value, 'covered_count', isNumber)
    && has(value, 'total_count', isNumber)
    && has(value, 'scored_count', isNumber)
}

export function isResearchJob(value: unknown): value is ResearchJob {
  return isRecord(value)
    && has(value, 'job_id', isString)
    && has(value, 'ts_code', isString)
    && has(value, 'name', isString)
    && has(value, 'status', isString)
    && has(value, 'stage', isString)
    && optional(value, 'run_id', isNullableString)
    && optional(value, 'notification_id', isNullableString)
    && optional(value, 'error_code', isNullableString)
    && has(value, 'created_at', isString)
    && has(value, 'updated_at', isString)
}

export function isResearchJobList(value: unknown): value is ResearchJobList {
  return isRecord(value) && Array.isArray(value.items) && value.items.every(isResearchJob)
}

const credentialSources = new Set(['saved', 'env', 'platform', 'unset'])
const tushareCredentialSources = new Set(['saved', 'env', 'unset'])

const thinkingModes = new Set(['auto', 'enabled', 'disabled'])
const deploymentModes = new Set(['local', 'cloud'])

function isBriefQuota(value: unknown): boolean {
  return isRecord(value)
    && has(value, 'total', isNumber)
    && has(value, 'used', isNumber)
    && has(value, 'reserved', isNumber)
    && has(value, 'remaining', isNullableNumber)
    && has(value, 'unlimited', isBoolean)
}

function isLLMProviderPreset(value: unknown): value is LLMProviderPreset {
  return isRecord(value)
    && has(value, 'id', isString)
    && has(value, 'label', isString)
    && has(value, 'base_url', isString)
    && has(value, 'default_model', isString)
    && Array.isArray(value.models)
    && value.models.every(isString)
    && optional(value, 'reasoning_models', isStringArray)
}

export function isRuntimeConfig(value: unknown): value is RuntimeConfig {
  return isRecord(value)
    && has(value, 'llm_enabled', isBoolean)
    && has(value, 'llm_base_url', isString)
    && has(value, 'llm_model', isString)
    && has(value, 'has_llm_api_key', isBoolean)
    && optional(value, 'llm_api_key_masked', isNullableString)
    && has(value, 'llm_api_key_source', (s) => isString(s) && credentialSources.has(s))
    && optional(value, 'deployment_mode', (m) => isString(m) && deploymentModes.has(m))
    && optional(value, 'llm_managed_by_platform', isBoolean)
    && optional(value, 'max_debate_rounds', isNumber)
    && optional(value, 'can_manage_credentials', isBoolean)
    && optional(value, 'can_customize_strategies', isBoolean)
    && optional(value, 'brief_quota', (q) => q === null || isBriefQuota(q))
    && has(value, 'llm_timeout_seconds', isNumber)
    && has(value, 'llm_max_tokens', isNumber)
    && optional(value, 'llm_thinking_mode', (m) => isString(m) && thinkingModes.has(m))
    && optional(value, 'llm_debate_rounds', isNumber)
    && optional(value, 'agent_strategy_pack_id', isString)
    && optional(value, 'scoring_strategy_id', isString)
    && has(value, 'has_tushare_token', isBoolean)
    && optional(value, 'tushare_token_masked', isNullableString)
    && has(value, 'tushare_token_source', (s) => isString(s) && tushareCredentialSources.has(s))
    && optional(value, 'updated_at', isNullableString)
    && Array.isArray(value.presets)
    && value.presets.every(isLLMProviderPreset)
}

export function isConnectionTestResult(value: unknown): value is ConnectionTestResult {
  return isRecord(value)
    && has(value, 'ok', isBoolean)
    && has(value, 'target', (t) => t === 'llm' || t === 'tushare')
    && has(value, 'provider_url', isString)
    && optional(value, 'model', isNullableString)
    && has(value, 'latency_ms', isNumber)
    && has(value, 'message', isString)
    && optional(value, 'error_code', isNullableString)
}

export function isAgentStrategies(value: unknown): value is AgentStrategies {
  return isRecord(value)
    && has(value, 'active_pack_id', isString)
    && has(value, 'active_version_tag', isString)
    && isRecord(value.role_labels)
    && isRecord(value.role_overrides)
    && optional(value, 'can_customize', isBoolean)
    && optional(value, 'can_export', isBoolean)
    && optional(value, 'ota_managed', isBoolean)
    && Array.isArray(value.packs)
    && value.packs.every((pack) => isRecord(pack) && has(pack, 'pack_id', isString) && has(pack, 'display_name', isString) && isRecord(pack.roles))
}

export function isScoringStrategies(value: unknown): value is ScoringStrategies {
  return isRecord(value)
    && has(value, 'active_strategy_id', isString)
    && has(value, 'active_policy_version', isString)
    && has(value, 'active_fingerprint', isString)
    && optional(value, 'can_customize', isBoolean)
    && optional(value, 'can_export', isBoolean)
    && optional(value, 'ota_managed', isBoolean)
    && Array.isArray(value.registered_calculators)
    && Array.isArray(value.strategies)
    && value.strategies.every((s) => isRecord(s) && has(s, 'strategy_id', isString) && has(s, 'display_name', isString))
}
