import type {
  Assessment,
  BriefScenario,
  ClaimEvidence,
  DebateRelation,
  DebateVerdict,
  DebateVerdictOutcome,
  ExecutiveBrief,
  FrozenSnapshot,
  JsonRecord,
  ResearchRunDetail,
  Source,
} from '../../types/api'
import { attentionRatingPresentation, normalizeRatingLabel } from './attentionRatingPresentation'
import { briefStatusPresentation } from './briefStatusPresentation'
import {
  evaluateDebateIntegrity,
  presentAssessmentOutcomeNotice,
  type DebateIntegrityReport,
  type DebateIntegrityTone,
} from './debateIntegrity'
import { formatDate } from './format'

export type CanonicalAgentName = 'manager' | 'bull' | 'bear' | 'technical' | 'fundamental' | 'news'

export interface BriefSourceItem {
  refCode: string
  sourceId: string
  sourceType: string
  sourceTypeLabel: string
  title: string
  publishedAt: string
  excerpt: string
  url: string | null
}

export interface BriefFactorItem {
  key: string
  label: string
  score: number | null
  scoreText: string
  weightText: string | null
  contributionText: string | null
  status: string
  statusLabel: string
  covered: boolean
}

export interface BriefTechnicalVotesView {
  oscBear: number
  oscNeutral: number
  oscBull: number
  oscRating: string
  maBear: number
  maNeutral: number
  maBull: number
  maRating: string
  tvBear: number
  tvNeutral: number
  tvBull: number
  tvTotal: number
  tvRating: string
}

export interface BriefHardRiskFlagView {
  code: string
  label: string
  sourceRef: string | null
  severe: boolean
}

export interface BriefScorecardView {
  score: number | null
  scoreText: string
  ratingLabel: string
  ratingColor: string
  ratingTone: string
  baseScoreText: string | null
  riskPenalty: number | null
  coverageRatePct: number | null
  coverageText: string
  styleLabel: string
  industryKindLabel: string | null
  asOfText: string | null
  hardRiskTriggered: boolean | null
  hardRiskLabel: string
  hardRiskFlags: BriefHardRiskFlagView[]
  factors: BriefFactorItem[]
  technicalVotes: BriefTechnicalVotesView | null
  dataGaps: string[]
  riskNotCovered: string[]
}

export interface BriefVerdictIssueView {
  topic: string
  verdict: DebateVerdictOutcome
  verdictLabel: string
  verdictTone: 'bull' | 'bear' | 'balanced' | 'warning'
  evidenceAssessment: string
  resolutionCondition: string
  bullClaimIds: string[]
  bearClaimIds: string[]
}

export interface BriefVerdictView {
  roundsCompleted: number
  stoppedReasonLabel: string
  stoppedReasonTone: DebateIntegrityTone
  debateComplete: boolean | null
  consensusPoints: string[]
  issues: BriefVerdictIssueView[]
  keyWatchTriggers: string[]
}

export interface BriefTargetPreview {
  claimId: string
  excerpt: string
}

export interface BriefClaimView {
  claimId: string | null
  relationLabel: string | null
  relationTone: 'open' | 'rebut' | 'defend' | 'concede' | 'synthesize' | 'neutral'
  claim: string
  targetPreviews: BriefTargetPreview[]
  invalidationCondition: string | null
  evidenceRefs: string[]
  evidenceCount: number
}

export interface BriefAssessmentView {
  canonicalName: CanonicalAgentName
  agentLabel: string
  confidencePct: number | null
  outcomeNotice: string | null
  summary: string
  claims: BriefClaimView[]
  uncertainties: string[]
  evidenceRefs: string[]
  evidenceCount: number
}

export interface BriefDebateRoundView {
  roundNumber: number
  title: string
  badge: string
  bull: BriefAssessmentView | null
  bear: BriefAssessmentView | null
}

export interface BriefTimelineItemView {
  title: string
  timeText: string
  meta: string
  description: string
  kind: 'event' | 'source'
}

export interface BriefBulkMarketArchiveSummary {
  count: number
  fromDate: string
  toDate: string
  sampleIds: string[]
  items: BriefSourceItem[]
}

export interface BriefScenarioView {
  label: string
  condition: string
  implication: string
  watchMetric: string
}

export interface BriefExecutiveView {
  fromStructured: boolean
  headline: string
  verdictTag: string
  coreThesis: string
  keyDrivers: string[]
  keyRisks: string[]
  scenarios: BriefScenarioView[]
  watchChecklist: string[]
  coverageNote: string | null
}

export interface BriefReportModel {
  runId: string
  tsCode: string
  stockName: string
  createdAtText: string
  generatedAtText: string
  modelName: string
  snapshotState: string
  snapshotStateLabel: string
  riskLevel: string
  riskShortLabel: string
  riskLabel: string
  evidenceLabel: string
  evidenceCompletenessPct: number
  managerLabel: string
  managerWarning: boolean
  finalSummary: string
  executive: BriefExecutiveView
  evidenceNotes: string[]
  prioritySources: BriefSourceItem[]
  thesisPreview: string
  citedFacts: { claim: string, sources: BriefSourceItem[] }[]
  disclaimer: string
  hasSnapshot: boolean
  scorecard: BriefScorecardView | null
  verdict: BriefVerdictView | null
  debateIntegrity: DebateIntegrityReport
  hasAdversarialDebate: boolean
  debateRounds: BriefDebateRoundView[]
  legacyBull: BriefAssessmentView[]
  legacyBear: BriefAssessmentView[]
  managerAssessments: BriefAssessmentView[]
  domainAssessments: {
    technical: BriefAssessmentView[]
    fundamental: BriefAssessmentView[]
    news: BriefAssessmentView[]
  }
  timeline: BriefTimelineItemView[]
  sources: BriefSourceItem[]
  bulkMarketArchive: BriefBulkMarketArchiveSummary | null
  totalSourceCount: number
  unresolvedSourceIds: string[]
  snapshotDataGaps: string[]
}

const AGENT_ALIASES: Record<string, CanonicalAgentName> = {
  manager: 'manager',
  llm_synthesizer: 'manager',
  research_manager: 'manager',
  bull: 'bull',
  bull_researcher: 'bull',
  bear: 'bear',
  bear_researcher: 'bear',
  technical: 'technical',
  technical_analyst: 'technical',
  fundamental: 'fundamental',
  fundamental_analyst: 'fundamental',
  news: 'news',
  news_event_analyst: 'news',
  event_analysis: 'news',
}

const AGENT_LABELS: Record<CanonicalAgentName, string> = {
  manager: '综合研究主编 · 结论复核',
  bull: '多头视角（Bull）',
  bear: '空头视角（Bear）',
  technical: '技术面分析',
  fundamental: '基本面分析',
  news: '公告与事件分析',
}

const FACTOR_LABELS: Record<string, string> = {
  technical: '技术面',
  fundamental: '基本面',
  valuation: '同业估值',
  liquidity_position: '量位防线',
  risk_lowvol: '低波回撤',
  event: '公告与事件',
}

const FACTOR_ORDER = ['technical', 'fundamental', 'valuation', 'liquidity_position', 'risk_lowvol', 'event']

const FACTOR_STATUS_LABELS: Record<string, string> = {
  available: '已覆盖',
  missing: '未覆盖',
  stale: '数据偏旧',
  not_covered: '未覆盖',
  invalid: '校验未通过',
}

const POLICY_LABELS: Record<string, string> = {
  'attention-v4-short-momentum': '短线动量防追高',
  'attention-v4-balanced': '中线防追高均衡',
  'attention-v4-value-lowvol': '长线价值低波防守',
}

const STYLE_LABELS: Record<string, string> = {
  momentum: '动量策略',
  balanced: '均衡策略',
  value: '价值防守策略',
}

const INDUSTRY_KIND_LABELS: Record<string, string> = {
  non_financial: '非金融行业',
  financial: '金融行业',
  unknown: '行业未分类',
}

const SNAPSHOT_STATE_LABELS: Record<string, string> = {
  valid: '归档快照完整',
  legacy_missing: '历史简报（无快照）',
  invalid: '归档快照异常',
}

const SOURCE_TYPE_LABELS: Record<string, string> = {
  market: '行情数据',
  announcement: '官方公告',
  news: '财经资讯',
  financial: '财务指标',
  valuation: '估值分位',
  scorecard: '评分快照',
  risk: '风控核查',
  industry: '行业归属',
  technical: '技术指标',
}

const RISK_SHORT_LABELS: Record<string, string> = {
  low: '较低',
  medium: '中等',
  high: '较高',
  critical: '偏高',
}

const RELATION_LABELS: Record<DebateRelation, string> = {
  open: '独立立论',
  rebut: '交叉反驳',
  defend: '正面辩护',
  concede: '承认边界',
  synthesize: '综合裁决',
}

const VERDICT_META: Record<DebateVerdictOutcome, { label: string; tone: BriefVerdictIssueView['verdictTone'] }> = {
  bull_stronger: { label: '多头论据占优', tone: 'bull' },
  bear_stronger: { label: '空头风险占优', tone: 'bear' },
  balanced: { label: '多空势均力敌', tone: 'balanced' },
  insufficient_evidence: { label: '待进一步验证', tone: 'warning' },
}

const STOPPED_REASON_LABELS: Record<DebateVerdict['stopped_reason'], string> = {
  max_rounds: '完成既定轮次',
  converged: '核心论据收敛',
  insufficient_upstream: '部分维度待补齐',
}

const DEFAULT_DISCLAIMER = '本简报仅供研究参考，不构成任何投资建议或交易指引。'

export function presentBriefText(value: string): string {
  return value
    .replace(
      /评级为\s*(strong_bull|bull|neutral|bear|strong_bear|strong_attention|moderate_attention|cautious_avoid|watch|avoid|moderate|strong)/gi,
      (_all, rating: string) => `评级为${normalizeRatingLabel(rating)}`,
    )
    .replace(/stage=research_manager; reason_code=structured_output_invalid; attempts=2/g, '综合摘要在生成时未通过结构化校验。')
    .replace(/final_reason_code=schema_invalid/g, '原因：返回字段不符合格式。')
    .replace(/final_reason_code=token_truncated/g, '原因：输出超出单次长度上限被截断，可重新生成。')
    .replace(/final_reason_code=json_invalid/g, '原因：返回内容不是有效 JSON。')
    .replace(/final_reason_code=source_reference_invalid/g, '原因：来源引用校验未通过。')
    .replace(/final_reason_code=claim_reference_invalid/g, '原因：论点引用校验未通过。')
    .replace(/final_reason_code=narrative_invalid/g, '原因：结论措辞触发合规拦截。')
    .replace(/final_reason_code=structured_contract_invalid/g, '原因：返回内容未满足结构化契约。')
}

export function sanitizeControlChars(value: string): string {
  return Array.from(value, (character) => {
    const code = character.codePointAt(0) ?? 0
    if (code === 10 || code === 9) return character
    if (code <= 31 || code === 127) return ' '
    return character
  }).join('')
}

export function sanitizeExternalUrl(url: string | null | undefined): string | null {
  if (!url) return null
  const trimmed = url.trim()
  if (!trimmed) return null
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.href
    }
    return null
  } catch {
    return null
  }
}

export function safeReportBasename(run: Pick<ResearchRunDetail, 'ts_code' | 'run_id'>): string {
  const clean = (value: string) => value.replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'archive'
  return `finscope-${clean(run.ts_code)}-${clean(run.run_id)}`
}

export function safeReportFilename(
  run: Pick<ResearchRunDetail, 'ts_code' | 'run_id'>,
  options?: { includeDebate?: boolean; includeSources?: boolean },
): string {
  const suffix = options?.includeDebate && options?.includeSources
    ? '-full'
    : options?.includeDebate
      ? '-debate'
      : options?.includeSources
        ? '-sources'
        : ''
  return `${safeReportBasename(run)}${suffix}.html`
}

function asNumber(value: unknown): number | undefined {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

function asNonEmptyString(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.filter((item): item is string => typeof item === 'string' && item.trim().length > 0).map((item) => item.trim())
}

function asRecord(value: unknown): JsonRecord | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value) ? (value as JsonRecord) : null
}

function formatScore(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}

function dedupeStrings(items: string[]): string[] {
  const seen = new Set<string>()
  const result: string[] = []
  for (const item of items) {
    const cleaned = sanitizeControlChars(item).trim()
    if (cleaned && !seen.has(cleaned)) {
      seen.add(cleaned)
      result.push(cleaned)
    }
  }
  return result
}

function trimSentence(value: string, maxLen: number): string {
  const normalized = sanitizeControlChars(value).replace(/\s+/g, ' ').trim()
  if (normalized.length <= maxLen) return normalized
  return `${normalized.slice(0, maxLen - 1).trimEnd()}…`
}

function firstSentence(value: string, maxLen = 64): string {
  const normalized = sanitizeControlChars(value).replace(/\s+/g, ' ').trim()
  if (!normalized) return ''
  const parts = normalized.split(/[。！？!?]/)
  const lead = (parts[0] ?? normalized).trim()
  return trimSentence(lead || normalized, maxLen)
}

function extractTechnicalVotes(scorecard: JsonRecord): BriefTechnicalVotesView | null {
  const details = asRecord(scorecard.factor_details)
  const tech = details ? asRecord(details.technical) : null
  if (!tech) return null

  const oscBear = asNumber(tech.osc_bear)
  const oscNeutral = asNumber(tech.osc_neutral)
  const oscBull = asNumber(tech.osc_bull)
  const maBear = asNumber(tech.ma_bear)
  const maNeutral = asNumber(tech.ma_neutral)
  const maBull = asNumber(tech.ma_bull)
  const tvBear = asNumber(tech.tv_bear)
  const tvNeutral = asNumber(tech.tv_neutral)
  const tvBull = asNumber(tech.tv_bull)
  const tvTotal = asNumber(tech.tv_total)

  if (
    oscBear === undefined || oscNeutral === undefined || oscBull === undefined
    || maBear === undefined || maNeutral === undefined || maBull === undefined
    || tvBear === undefined || tvNeutral === undefined || tvBull === undefined
    || tvTotal === undefined
  ) {
    return null
  }

  return {
    oscBear,
    oscNeutral,
    oscBull,
    oscRating: normalizeRatingLabel(tech.osc_rating) || '中立',
    maBear,
    maNeutral,
    maBull,
    maRating: normalizeRatingLabel(tech.ma_rating) || '中立',
    tvBear,
    tvNeutral,
    tvBull,
    tvTotal,
    tvRating: normalizeRatingLabel(tech.tv_rating) || '中立',
  }
}

function extractHardRiskFlags(scorecard: JsonRecord, sourceRefMap: Map<string, string>): BriefHardRiskFlagView[] {
  const rawFlags = scorecard.hard_risk_flags
  if (!Array.isArray(rawFlags)) return []

  const flags: BriefHardRiskFlagView[] = []
  for (const entry of rawFlags) {
    if (typeof entry === 'string' && entry.trim()) {
      flags.push({ code: entry.trim(), label: entry.trim(), sourceRef: null, severe: true })
      continue
    }
    const rec = asRecord(entry)
    if (!rec) continue
    const code = asNonEmptyString(rec.code) ?? 'hard_risk'
    const label = asNonEmptyString(rec.label) ?? code
    const sourceId = asNonEmptyString(rec.source_id)
    flags.push({
      code,
      label: sanitizeControlChars(label),
      sourceRef: sourceId ? (sourceRefMap.get(sourceId) ?? sourceId) : null,
      severe: rec.severe !== false,
    })
  }
  return flags
}

function evidenceNotes(snapshot: FrozenSnapshot | null, sources: BriefSourceItem[]): string[] {
  if (!snapshot) return []
  const notes: string[] = []
  const sc = snapshot.scorecard
  const details = asRecord(sc.factor_details)
  const scores = asRecord(sc.factor_scores)
  const standard = ['attention-v4-balanced', 'attention-v4-value-lowvol', 'attention-v4-short-momentum']
  if (standard.includes(String(sc.policy_version)) && (asNumber(sc.coverage_rate) ?? 0) > 0 && scores && details) {
    for (const [key, score] of Object.entries(scores)) {
      const weight = asNumber(asRecord(details[key])?.weight)
      if (score === null && weight && weight > 0 && key !== 'event') {
        notes.push(`${FACTOR_LABELS[key] ?? key}未覆盖。评分公式暂按中性值 50 计入 ${formatScore(weight / 2)} 分，不代表该项表现中等。`)
      }
    }
  }
  const catalog = sources.filter((s) => s.sourceType === 'announcement' && !s.sourceId.startsWith('cninfo-body-'))
  const bodies = sources.filter((s) => s.sourceId.startsWith('cninfo-body-'))
  if (scores?.event === null && catalog.length) {
    notes.push('有公告记录，事件项未计分。披露本身不能确定影响方向。')
  }
  for (const gap of snapshot.data_gaps ?? []) {
    if (/^(本次市场补数超时|业绩预告本次查询未返回记录|缺少同口径两期归母金额|同行分位有效样本不足)/.test(gap)) {
      notes.push(sanitizeControlChars(gap))
    }
  }
  if (catalog.length || bodies.length) {
    notes.push('归档含 ' + catalog.length + ' 条公告类来源，' + (bodies.length
      ? '其中 ' + bodies.length + ' 份附有可定位的 PDF 摘录。'
      : '未保存可定位的 PDF 摘录。仅凭标题无法确认金额或结果。'))
  }
  return notes
}

function buildScorecardView(snapshot: FrozenSnapshot, sourceRefMap: Map<string, string>): BriefScorecardView {
  const sc = snapshot.scorecard
  const score = asNumber(sc.score) ?? null
  const ratingPres = attentionRatingPresentation(sc.rating, score ?? undefined)
  const baseScore = asNumber(sc.base_score)
  const riskPenalty = asNumber(sc.risk_penalty) ?? null
  const coverage = asNumber(sc.coverage_rate)
  const coverageRatePct = coverage !== undefined ? Math.round(coverage * 100) : null
  const hardRiskTriggered = typeof sc.hard_risk_triggered === 'boolean' ? sc.hard_risk_triggered : null

  const policyVersion = asNonEmptyString(sc.policy_version)
  const rawStyle = asNonEmptyString(sc.style)
  const styleLabel = (policyVersion && POLICY_LABELS[policyVersion])
    ?? (rawStyle && STYLE_LABELS[rawStyle])
    ?? policyVersion
    ?? rawStyle
    ?? '标准策略'

  const rawIndustryKind = asNonEmptyString(sc.industry_kind)
  const industryKindLabel = rawIndustryKind ? (INDUSTRY_KIND_LABELS[rawIndustryKind] ?? rawIndustryKind) : null
  const asOfRaw = asNonEmptyString(sc.as_of)

  const rawFactorScores = asRecord(sc.factor_scores) ?? {}
  const rawFactorStatuses = asRecord(sc.factor_statuses) ?? {}
  const rawFactorDetails = asRecord(sc.factor_details) ?? {}
  const factorKeys = Array.from(new Set([...Object.keys(rawFactorScores), ...Object.keys(rawFactorStatuses)]))
  factorKeys.sort((a, b) => {
    const idxA = FACTOR_ORDER.indexOf(a)
    const idxB = FACTOR_ORDER.indexOf(b)
    if (idxA !== -1 && idxB !== -1) return idxA - idxB
    if (idxA !== -1) return -1
    if (idxB !== -1) return 1
    return a.localeCompare(b)
  })

  const factors: BriefFactorItem[] = factorKeys.map((key) => {
    const rawScore = asNumber(rawFactorScores[key]) ?? null
    const rawStatus = asNonEmptyString(rawFactorStatuses[key]) ?? (rawScore !== null ? 'available' : 'not_covered')
    const detail = asRecord(rawFactorDetails[key])
    const weight = detail ? asNumber(detail.weight) : undefined
    const contribution = detail ? asNumber(detail.contribution) : undefined
    const covered = rawScore !== null && rawStatus === 'available'
    return {
      key,
      label: FACTOR_LABELS[key] ?? key,
      score: rawScore,
      scoreText: rawScore !== null ? `${formatScore(rawScore)} 分` : '未覆盖',
      weightText: weight !== undefined ? `${formatScore(weight)}%` : null,
      contributionText: contribution !== undefined ? `+${formatScore(contribution)}` : null,
      status: rawStatus,
      statusLabel: FACTOR_STATUS_LABELS[rawStatus] ?? rawStatus,
      covered,
    }
  })

  const hardRiskFlags = extractHardRiskFlags(sc, sourceRefMap)
  const hardRiskLabel = hardRiskTriggered === true
    ? `已触发${hardRiskFlags.length > 0 ? `（${hardRiskFlags.length} 项）` : ''}`
    : hardRiskTriggered === false
      ? '未触发'
      : '未覆盖'

  const dataGaps = dedupeStrings([...snapshot.data_gaps, ...asStringArray(sc.data_gaps)])
  const riskNotCovered = dedupeStrings(asStringArray(sc.risk_not_covered))

  return {
    score,
    scoreText: score !== null ? formatScore(score) : '未覆盖',
    ratingLabel: ratingPres.label,
    ratingColor: ratingPres.color,
    ratingTone: ratingPres.tone,
    baseScoreText: baseScore !== undefined ? `${formatScore(baseScore)} 分` : null,
    riskPenalty,
    coverageRatePct,
    coverageText: coverageRatePct !== null ? `${coverageRatePct}%` : '未覆盖',
    styleLabel,
    industryKindLabel,
    asOfText: asOfRaw ? formatDate(asOfRaw) : null,
    hardRiskTriggered,
    hardRiskLabel,
    hardRiskFlags,
    factors,
    technicalVotes: extractTechnicalVotes(sc),
    dataGaps,
    riskNotCovered,
  }
}

function isBulkDailyMarketBar(source: Source): boolean {
  if (source.source_type !== 'market') return false
  return /daily|日线行情/i.test(source.source_id) || /日线行情/.test(source.title)
}

function collectResearchCitedSourceIds(run: ResearchRunDetail): Set<string> {
  const cited = new Set<string>()
  const scaffoldAgents = new Set(['event_analysis', 'evidence_audit'])
  for (const assessment of run.brief.assessments) {
    if (scaffoldAgents.has(assessment.agent_name)) continue
    for (const id of assessment.evidence_ids) cited.add(id)
    for (const item of assessment.claim_evidence ?? []) {
      for (const id of item.evidence_ids) cited.add(id)
    }
  }
  const rawFlags = run.snapshot?.scorecard.hard_risk_flags
  if (Array.isArray(rawFlags)) {
    for (const entry of rawFlags) {
      const rec = asRecord(entry)
      const sourceId = rec ? asNonEmptyString(rec.source_id) : null
      if (sourceId) cited.add(sourceId)
    }
  }
  return cited
}

const REPEATED_DAILY_SOURCE_ID_RUN = /(?:[a-z0-9_]+-daily-[A-Za-z0-9._-]+)(?:[、,，]\s*(?:[a-z0-9_]+-daily-[A-Za-z0-9._-]+)){4,}/gi

function compactSourceExcerpt(excerpt: string): string {
  const cleaned = sanitizeControlChars(excerpt)
  return cleaned.replace(REPEATED_DAILY_SOURCE_ID_RUN, (match) => {
    const ids = match
      .split(/[、,，]\s*/)
      .map((item) => item.trim())
      .filter(Boolean)
    if (ids.length <= 4) return match
    return `${ids[0]} … ${ids[ids.length - 1]}（共 ${ids.length} 条日线来源）`
  })
}

function toBriefSourceItem(source: Source, refCode: string): BriefSourceItem {
  return {
    refCode,
    sourceId: source.source_id,
    sourceType: source.source_type,
    sourceTypeLabel: SOURCE_TYPE_LABELS[source.source_type] ?? source.source_type,
    title: sanitizeControlChars(source.title),
    publishedAt: formatDate(source.published_at),
    excerpt: compactSourceExcerpt(source.excerpt),
    url: sanitizeExternalUrl(source.url),
  }
}

function buildSourceList(run: ResearchRunDetail): {
  sources: BriefSourceItem[]
  bulkMarketArchive: BriefBulkMarketArchiveSummary | null
  totalSourceCount: number
  refMap: Map<string, string>
} {
  const snapshot = run.snapshot
  if (!snapshot) {
    return { sources: [], bulkMarketArchive: null, totalSourceCount: 0, refMap: new Map() }
  }
  const rawSources: Source[] = Object.values(snapshot.sources)
  const citedIds = collectResearchCitedSourceIds(run)

  const featuredRaw: Source[] = []
  const bulkMarketRaw: Source[] = []
  for (const source of rawSources) {
    if (isBulkDailyMarketBar(source) && !citedIds.has(source.source_id) && rawSources.length > 20) {
      bulkMarketRaw.push(source)
    } else {
      featuredRaw.push(source)
    }
  }

  featuredRaw.sort((a, b) => {
    const aCited = citedIds.has(a.source_id) ? 0 : 1
    const bCited = citedIds.has(b.source_id) ? 0 : 1
    if (aCited !== bCited) return aCited - bCited
    const aMarket = a.source_type === 'market' ? 1 : 0
    const bMarket = b.source_type === 'market' ? 1 : 0
    if (aMarket !== bMarket) return aMarket - bMarket
    return b.published_at.localeCompare(a.published_at)
  })

  const refMap = new Map<string, string>()
  const sources: BriefSourceItem[] = featuredRaw.map((source, index) => {
    const refCode = `S${index + 1}`
    refMap.set(source.source_id, refCode)
    return toBriefSourceItem(source, refCode)
  })

  let bulkMarketArchive: BriefBulkMarketArchiveSummary | null = null
  if (bulkMarketRaw.length > 0) {
    const sortedBulk = [...bulkMarketRaw].sort((a, b) => a.published_at.localeCompare(b.published_at))
    const bulkItems = sortedBulk.map((source, idx) => {
      const refCode = `M${idx + 1}`
      refMap.set(source.source_id, refCode)
      return toBriefSourceItem(source, refCode)
    })
    bulkMarketArchive = {
      count: bulkItems.length,
      fromDate: bulkItems[0].publishedAt,
      toDate: bulkItems[bulkItems.length - 1].publishedAt,
      sampleIds: [bulkItems[0].sourceId, bulkItems[bulkItems.length - 1].sourceId].filter(
        (id, idx, arr) => arr.indexOf(id) === idx,
      ),
      items: bulkItems,
    }
  }

  return {
    sources,
    bulkMarketArchive,
    totalSourceCount: rawSources.length,
    refMap,
  }
}

function resolveEvidenceRefs(ids: string[], sourceRefMap: Map<string, string>): string[] {
  const result: string[] = []
  const seen = new Set<string>()
  for (const id of ids) {
    const ref = sourceRefMap.get(id) ?? id
    if (!seen.has(ref)) {
      seen.add(ref)
      result.push(ref)
    }
  }
  return result
}

function buildClaimsView(
  assessment: Assessment,
  claimLookup: Map<string, string>,
  sourceRefMap: Map<string, string>,
): BriefClaimView[] {
  if (assessment.claim_evidence && assessment.claim_evidence.length > 0) {
    return assessment.claim_evidence.map((item: ClaimEvidence) => {
      const targetPreviews: BriefTargetPreview[] = (item.target_claim_ids ?? []).map((targetId) => {
        const matched = claimLookup.get(targetId)
        const excerpt = matched
          ? (matched.length > 90 ? `${matched.slice(0, 90)}…` : matched)
          : '对应前序论点'
        return { claimId: targetId, excerpt }
      })
      const rel = item.relation ?? null
      return {
        claimId: item.claim_id ?? null,
        relationLabel: rel ? (RELATION_LABELS[rel] ?? rel) : null,
        relationTone: rel ?? 'neutral',
        claim: sanitizeControlChars(presentBriefText(item.claim)),
        targetPreviews,
        invalidationCondition: item.invalidation_condition
          ? sanitizeControlChars(presentBriefText(item.invalidation_condition))
          : null,
        evidenceRefs: resolveEvidenceRefs(item.evidence_ids, sourceRefMap),
        evidenceCount: item.evidence_ids.length,
      }
    })
  }

  return assessment.claims.map((claim) => ({
    claimId: null,
    relationLabel: null,
    relationTone: 'neutral',
    claim: sanitizeControlChars(presentBriefText(claim)),
    targetPreviews: [],
    invalidationCondition: null,
    evidenceRefs: [],
    evidenceCount: 0,
  }))
}

function buildAssessmentView(
  assessment: Assessment,
  canonicalName: CanonicalAgentName,
  claimLookup: Map<string, string>,
  sourceRefMap: Map<string, string>,
): BriefAssessmentView {
  return {
    canonicalName,
    agentLabel: AGENT_LABELS[canonicalName],
    confidencePct: Number.isFinite(assessment.confidence) ? Math.round(assessment.confidence * 100) : null,
    outcomeNotice: presentAssessmentOutcomeNotice(assessment),
    summary: sanitizeControlChars(presentBriefText(assessment.summary)),
    claims: buildClaimsView(assessment, claimLookup, sourceRefMap),
    uncertainties: assessment.uncertainties.map((item) => sanitizeControlChars(presentBriefText(item))),
    evidenceRefs: resolveEvidenceRefs(assessment.evidence_ids, sourceRefMap),
    evidenceCount: assessment.evidence_ids.length,
  }
}

function roundMeta(roundNumber: number): { title: string; badge: string } {
  if (roundNumber === 1) return { title: '第 1 轮 · 独立立论', badge: '独立立论' }
  if (roundNumber === 2) return { title: '第 2 轮 · 交叉质询', badge: '交叉质询' }
  return { title: `第 ${roundNumber} 轮 · 深度反驳`, badge: '深度交锋' }
}

function buildVerdictView(
  verdict: DebateVerdict | null | undefined,
  integrity: DebateIntegrityReport,
): BriefVerdictView | null {
  if (!verdict) return null
  return {
    roundsCompleted: verdict.rounds_completed,
    stoppedReasonLabel: integrity.stoppedReasonLabel || (STOPPED_REASON_LABELS[verdict.stopped_reason] ?? verdict.stopped_reason),
    stoppedReasonTone: integrity.stoppedReasonTone,
    debateComplete: integrity.debateComplete,
    consensusPoints: integrity.allowConsensus
      ? verdict.consensus_points.map((item) => sanitizeControlChars(presentBriefText(item)))
      : [],
    issues: integrity.issues.map((issue) => {
      const meta = VERDICT_META[issue.verdict] ?? { label: issue.verdict, tone: 'balanced' as const }
      return {
        topic: sanitizeControlChars(presentBriefText(issue.topic)),
        verdict: issue.verdict,
        verdictLabel: meta.label,
        verdictTone: meta.tone,
        evidenceAssessment: sanitizeControlChars(presentBriefText(issue.evidence_assessment)),
        resolutionCondition: sanitizeControlChars(presentBriefText(issue.resolution_condition)),
        bullClaimIds: [...issue.bull_claim_ids],
        bearClaimIds: [...issue.bear_claim_ids],
      }
    }),
    keyWatchTriggers: verdict.key_watch_triggers.map((item) => sanitizeControlChars(presentBriefText(item))),
  }
}

function buildTimeline(run: ResearchRunDetail, sources: BriefSourceItem[]): BriefTimelineItemView[] {
  const event = run.brief.event
  const eventTitle = asNonEmptyString(event.title) ?? asNonEmptyString(event.name) ?? '研究触发事件'
  const eventDesc = asNonEmptyString(event.summary) ?? asNonEmptyString(event.description) ?? '研究快照生成节点'
  const items: BriefTimelineItemView[] = [
    {
      title: sanitizeControlChars(eventTitle),
      timeText: formatDate(run.brief.generated_at),
      meta: '归档节点',
      description: sanitizeControlChars(eventDesc),
      kind: 'event',
    },
  ]

  for (const source of sources) {
    if (source.sourceType === 'market') continue
    items.push({
      title: source.title,
      timeText: source.publishedAt,
      meta: `${source.sourceTypeLabel} · [${source.refCode}]`,
      description: source.excerpt,
      kind: 'source',
    })
  }
  return items
}

function buildMergedCoverageNote(params: {
  hasSnapshot: boolean
  scorecard: BriefScorecardView | null
  unresolvedSourceIds: string[]
  modelCoverageNote: string | null
}): string | null {
  const { hasSnapshot, scorecard, unresolvedSourceIds, modelCoverageNote } = params
  const parts: string[] = []
  if (!hasSnapshot) {
    parts.push('历史简报未保存评分与证据快照，未用当前数据回填')
  } else if (scorecard) {
    const uncoveredFactors = dedupeStrings(
      scorecard.factors.filter((f) => !f.covered).map((f) => f.label),
    )
    if (uncoveredFactors.length > 0) parts.push(`未覆盖维度：${uncoveredFactors.join('、')}`)
    if (scorecard.dataGaps.length > 0) parts.push(`数据缺口：${scorecard.dataGaps.join('；')}`)
    if (scorecard.riskNotCovered.length > 0) parts.push(`未覆盖风控：${scorecard.riskNotCovered.join('、')}`)
    if (unresolvedSourceIds.length > 0) {
      parts.push(`未解析来源：${dedupeStrings(unresolvedSourceIds).join('、')}`)
    }
  }

  const normalizedModelNote = modelCoverageNote ? sanitizeControlChars(presentBriefText(modelCoverageNote)).trim() : ''
  if (normalizedModelNote) {
    const combinedFrozen = parts.join('；')
    if (!combinedFrozen.includes(normalizedModelNote)) {
      parts.push(parts.length > 0 ? `模型备注：${normalizedModelNote}` : normalizedModelNote)
    }
  }
  return parts.length > 0 ? parts.join('；') : null
}

function mapStructuredExecutive(
  raw: ExecutiveBrief,
  coverageContext: {
    hasSnapshot: boolean
    scorecard: BriefScorecardView | null
    unresolvedSourceIds: string[]
  },
): BriefExecutiveView {
  return {
    fromStructured: true,
    headline: sanitizeControlChars(presentBriefText(raw.headline)),
    verdictTag: sanitizeControlChars(presentBriefText(raw.verdict_tag)),
    coreThesis: sanitizeControlChars(presentBriefText(raw.core_thesis)),
    keyDrivers: dedupeStrings(raw.key_drivers.map((item) => presentBriefText(item))),
    keyRisks: dedupeStrings(raw.key_risks.map((item) => presentBriefText(item))),
    scenarios: raw.scenarios.map((item: BriefScenario) => ({
      label: sanitizeControlChars(presentBriefText(item.label)),
      condition: sanitizeControlChars(presentBriefText(item.condition)),
      implication: sanitizeControlChars(presentBriefText(item.implication)),
      watchMetric: sanitizeControlChars(presentBriefText(item.watch_metric)),
    })),
    watchChecklist: dedupeStrings(raw.watch_checklist.map((item) => presentBriefText(item))),
    coverageNote: buildMergedCoverageNote({
      ...coverageContext,
      modelCoverageNote: raw.coverage_note ?? null,
    }),
  }
}

function deriveFallbackExecutive(params: {
  stockName: string
  finalSummary: string
  scorecard: BriefScorecardView | null
  verdict: BriefVerdictView | null
  debateRounds: BriefDebateRoundView[]
  legacyBull: BriefAssessmentView[]
  legacyBear: BriefAssessmentView[]
  domainAssessments: {
    technical: BriefAssessmentView[]
    fundamental: BriefAssessmentView[]
    news: BriefAssessmentView[]
  }
  unresolvedSourceIds: string[]
  hasSnapshot: boolean
}): BriefExecutiveView {
  const {
    stockName,
    finalSummary,
    scorecard,
    verdict,
    debateRounds,
    legacyBull,
    legacyBear,
    domainAssessments,
    unresolvedSourceIds,
    hasSnapshot,
  } = params

  const isDegradedSummary =
    /综合模型两次未能产生可核验的结构化结论|本次未生成模型结论/.test(finalSummary)

  const bullList: BriefAssessmentView[] = debateRounds
    .map((round) => round.bull)
    .filter((item): item is BriefAssessmentView => item !== null)
    .concat(legacyBull)
  const bearList: BriefAssessmentView[] = debateRounds
    .map((round) => round.bear)
    .filter((item): item is BriefAssessmentView => item !== null)
    .concat(legacyBear)

  // Key drivers
  const driverCandidates: string[] = []
  if (verdict) driverCandidates.push(...verdict.consensusPoints)
  for (const bull of bullList) {
    for (const claim of bull.claims) driverCandidates.push(claim.claim)
  }
  if (driverCandidates.length === 0) {
    for (const item of [...domainAssessments.technical, ...domainAssessments.fundamental]) {
      if (item.claims[0]) driverCandidates.push(item.claims[0].claim)
      else if (item.summary) driverCandidates.push(firstSentence(item.summary, 90))
    }
  }
  const keyDrivers = dedupeStrings(driverCandidates).slice(0, 4).map((text) => trimSentence(text, 120))

  // Key risks
  const riskCandidates: string[] = []
  if (scorecard) {
    for (const flag of scorecard.hardRiskFlags) riskCandidates.push(`硬风险触发：${flag.label}`)
  }
  for (const bear of bearList) {
    for (const claim of bear.claims) riskCandidates.push(claim.claim)
  }
  if (verdict) {
    for (const issue of verdict.issues) {
      if (issue.verdict === 'bear_stronger' || issue.verdict === 'insufficient_evidence') {
        riskCandidates.push(`${issue.topic}：${issue.evidenceAssessment}`)
      }
    }
  }
  const keyRisks = dedupeStrings(riskCandidates).slice(0, 4).map((text) => trimSentence(text, 120))

  // Scenarios
  const scenarios: BriefScenarioView[] = []
  if (verdict && verdict.issues.length > 0) {
    for (const issue of verdict.issues.slice(0, 3)) {
      scenarios.push({
        label: trimSentence(issue.topic, 32),
        condition: trimSentence(issue.resolutionCondition, 140),
        implication: trimSentence(issue.evidenceAssessment, 140),
        watchMetric: `围绕「${trimSentence(issue.topic, 24)}」的后续财报、公告与量价验证`,
      })
    }
  } else {
    const bullInvalidation = bullList.flatMap((b) => b.claims).find((c) => c.invalidationCondition)?.invalidationCondition
    const bearInvalidation = bearList.flatMap((b) => b.claims).find((c) => c.invalidationCondition)?.invalidationCondition
    if (bearInvalidation) {
      scenarios.push({
        label: '乐观演化 · 压制缓解',
        condition: trimSentence(bearInvalidation, 140),
        implication: '当前主要风险担忧得到实质缓解，多头逻辑有望获得验证。',
        watchMetric: '定期财报与核心量价指标',
      })
    }
    if (bullInvalidation) {
      scenarios.push({
        label: '偏弱演化 · 支撑失效',
        condition: trimSentence(bullInvalidation, 140),
        implication: '现有核心正向支撑条件被打破，需重新评估基本面或趋势结构。',
        watchMetric: '关键均线、成交额与现金流变化',
      })
    }
  }

  // Watch checklist
  const watchCandidates: string[] = []
  if (verdict) watchCandidates.push(...verdict.keyWatchTriggers)
  if (watchCandidates.length === 0) {
    for (const scenario of scenarios) watchCandidates.push(scenario.condition)
  }
  const watchChecklist = dedupeStrings(watchCandidates).slice(0, 4).map((text) => trimSentence(text, 110))

  // Headline & verdict tag
  const ratingLabel = scorecard?.ratingLabel ?? '待评'
  const scorePart = scorecard?.score !== null && scorecard?.score !== undefined ? `${scorecard.scoreText} 分` : null
  let headline: string
  if (!isDegradedSummary && finalSummary) {
    headline = firstSentence(finalSummary, 48)
  } else if (scorePart && scorecard) {
    const topFactor = scorecard.factors
      .filter((f) => f.covered && f.score !== null)
      .sort((a, b) => (b.score ?? 0) - (a.score ?? 0))[0]
    const lowFactor = scorecard.factors
      .filter((f) => f.covered && f.score !== null)
      .sort((a, b) => (a.score ?? 0) - (b.score ?? 0))[0]
    if (topFactor && lowFactor && topFactor.key !== lowFactor.key) {
      headline = `综合评级${ratingLabel}（${scorePart}），${topFactor.label}相对占优，${lowFactor.label}承压`
    } else {
      headline = `${stockName}综合评级${ratingLabel}（${scorePart}），多空逻辑分化待验证`
    }
  } else {
    headline = `${stockName}阶段研究摘要`
  }

  const verdictTag = scorecard?.hardRiskTriggered
    ? '硬风险警示'
    : scorecard
      ? `${ratingLabel}${scorecard.score !== null ? ` · ${scorecard.scoreText}分` : ''}`
      : '历史归档摘要'

  // Core thesis
  let coreThesis = finalSummary
  if (isDegradedSummary) {
    const domainSnippets: string[] = []
    if (domainAssessments.technical[0]?.summary) {
      domainSnippets.push(`技术面：${firstSentence(domainAssessments.technical[0].summary, 110)}。`)
    }
    if (domainAssessments.fundamental[0]?.summary) {
      domainSnippets.push(`基本面：${firstSentence(domainAssessments.fundamental[0].summary, 110)}。`)
    }
    if (domainAssessments.news[0]?.summary) {
      domainSnippets.push(`事件面：${firstSentence(domainAssessments.news[0].summary, 110)}。`)
    }
    if (domainSnippets.length > 0) {
      coreThesis = domainSnippets.join('\n')
    }
  }

  const coverageNote = buildMergedCoverageNote({
    hasSnapshot,
    scorecard,
    unresolvedSourceIds,
    modelCoverageNote: null,
  })

  return {
    fromStructured: false,
    headline,
    verdictTag,
    coreThesis,
    keyDrivers,
    keyRisks,
    scenarios,
    watchChecklist,
    coverageNote,
  }
}

/**
 * Projects immutable archived DTO facts into a reader-first Chinese report model.
 * Internal prompts, prompt_version, and thought chains are deliberately excluded.
 */
// Never split a sentence at a number or drop its qualification.
function conciseThesis(text: string): string {
  if (text.length <= 160 && (text.match(/[-+]?\d+(?:\.\d+)?%?/g)?.length ?? 0) <= 3) return text.trim()
  const sentences = text.match(/[^。！？\n]+[。！？]?/gu) ?? []
  let preview = ''
  for (const sentence of sentences) {
    const next = (preview + sentence).trim()
    if (next.length > 160 || (next.match(/[-+]?\d+(?:\.\d+)?%?/g)?.length ?? 0) > 3) break
    preview = next
  }
  return preview
}

export function buildBriefReportModel(run: ResearchRunDetail): BriefReportModel {
  const { sources, bulkMarketArchive, totalSourceCount, refMap: sourceRefMap } = buildSourceList(run)

  const claimLookup = new Map<string, string>()
  for (const assessment of run.brief.assessments) {
    for (const item of assessment.claim_evidence ?? []) {
      if (item.claim_id) {
        claimLookup.set(item.claim_id, sanitizeControlChars(presentBriefText(item.claim)))
      }
    }
  }

  const rawGroups: Record<CanonicalAgentName, Assessment[]> = {
    manager: [],
    bull: [],
    bear: [],
    technical: [],
    fundamental: [],
    news: [],
  }

  const hasDedicatedNewsAnalyst = run.brief.assessments.some(
    (item) => item.agent_name === 'news_event_analyst' || item.agent_name === 'news',
  )

  for (const assessment of run.brief.assessments) {
    if (assessment.agent_name === 'event_analysis' && hasDedicatedNewsAnalyst) {
      continue
    }
    const canonical = AGENT_ALIASES[assessment.agent_name]
    if (canonical) rawGroups[canonical].push(assessment)
  }

  const status = briefStatusPresentation(
    run.brief.risk_level,
    run.brief.evidence_completeness,
    rawGroups.manager,
  )

  const hasAdversarialDebate = Boolean(run.brief.debate_verdict)
    || run.brief.assessments.some((item) => typeof item.debate_round === 'number' && item.debate_round >= 1)

  const roundBuckets = new Map<number, { bull: BriefAssessmentView | null; bear: BriefAssessmentView | null }>()
  if (hasAdversarialDebate) {
    for (const assessment of run.brief.assessments) {
      const canonical = AGENT_ALIASES[assessment.agent_name]
      if (canonical !== 'bull' && canonical !== 'bear') continue
      const r = assessment.debate_round ?? 1
      const bucket = roundBuckets.get(r) ?? { bull: null, bear: null }
      const view = buildAssessmentView(assessment, canonical, claimLookup, sourceRefMap)
      if (canonical === 'bull') bucket.bull = view
      else bucket.bear = view
      roundBuckets.set(r, bucket)
    }
  }

  const debateRounds: BriefDebateRoundView[] = Array.from(roundBuckets.entries())
    .sort((a, b) => a[0] - b[0])
    .map(([roundNumber, pair]) => ({
      roundNumber,
      ...roundMeta(roundNumber),
      bull: pair.bull,
      bear: pair.bear,
    }))

  const legacyBull = hasAdversarialDebate
    ? []
    : rawGroups.bull.map((item) => buildAssessmentView(item, 'bull', claimLookup, sourceRefMap))
  const legacyBear = hasAdversarialDebate
    ? []
    : rawGroups.bear.map((item) => buildAssessmentView(item, 'bear', claimLookup, sourceRefMap))

  const debateIntegrity = evaluateDebateIntegrity(run.brief.assessments, run.brief.debate_verdict)
  const rawManagerAssessments = rawGroups.manager.map((item) =>
    buildAssessmentView(item, 'manager', claimLookup, sourceRefMap),
  )
  const managerAssessments = debateIntegrity.isAdversarial
    && !debateIntegrity.allowComparativeExecutive
    && debateIntegrity.bannerMessage
    ? rawManagerAssessments.map((item) => ({
        ...item,
        summary: debateIntegrity.bannerMessage as string,
        uncertainties: item.uncertainties.map((entry) =>
          entry.startsWith('核心分歧：') ? (debateIntegrity.bannerMessage as string) : entry,
        ),
      }))
    : rawManagerAssessments

  const domainAssessments = {
    technical: rawGroups.technical.map((item) => buildAssessmentView(item, 'technical', claimLookup, sourceRefMap)),
    fundamental: rawGroups.fundamental.map((item) => buildAssessmentView(item, 'fundamental', claimLookup, sourceRefMap)),
    news: rawGroups.news.map((item) => buildAssessmentView(item, 'news', claimLookup, sourceRefMap)),
  }

  const stockName = sanitizeControlChars(run.name || '未命名标的')
  const rawFinalSummary = sanitizeControlChars(presentBriefText(run.brief.final_summary))
  const finalSummary = debateIntegrity.isAdversarial && !debateIntegrity.allowComparativeExecutive && debateIntegrity.bannerMessage
    ? debateIntegrity.bannerMessage
    : rawFinalSummary
  const scorecard = run.snapshot ? buildScorecardView(run.snapshot, sourceRefMap) : null
  const verdict = buildVerdictView(run.brief.debate_verdict, debateIntegrity)
  const unresolvedSourceIds = run.snapshot ? [...run.snapshot.unresolved_source_ids] : []

  const rawExecutive = run.brief.executive_brief && debateIntegrity.allowComparativeExecutive
    ? mapStructuredExecutive(run.brief.executive_brief, {
        hasSnapshot: run.snapshot !== null,
        scorecard,
        unresolvedSourceIds,
      })
    : deriveFallbackExecutive({
        stockName,
        finalSummary,
        scorecard,
        verdict,
        debateRounds,
        legacyBull,
        legacyBear,
        domainAssessments,
        unresolvedSourceIds,
        hasSnapshot: run.snapshot !== null,
      })

  const byRef = new Map(sources.map(source => [source.refCode, source]))
  const lookupFacts = (views: BriefAssessmentView[]) => views.flatMap(view =>
    view.claims.flatMap(({ claim, evidenceRefs }) => {
      const matched = evidenceRefs.map(ref => byRef.get(ref)).filter((s): s is BriefSourceItem => !!s)
      return matched.length && matched.length === evidenceRefs.length ? [{ claim, sources: matched }] : []
    }),
  )
  const domainFacts = Object.values(domainAssessments).flatMap(views => lookupFacts(views).slice(0, 1))
  const managerFacts = debateIntegrity.allowComparativeExecutive ? lookupFacts(managerAssessments) : []
  const citedFacts = (managerFacts.length ? managerFacts : domainFacts).slice(0, 3)

  const executive: BriefExecutiveView = (() => {
    if (!debateIntegrity.isAdversarial || debateIntegrity.allowComparativeExecutive || !debateIntegrity.bannerMessage) {
      return rawExecutive
    }
    const domainSnippets = domainFacts.map(fact => fact.claim)
    const safeThesis = domainSnippets.length
      ? domainSnippets.join('\n')
      : '没有可展示的领域结论，请查阅已保存的证据与缺口。'

    const mergedCoverage = [
      rawExecutive.coverageNote,
      `辩论完整性：${debateIntegrity.statusLabel}`,
    ].filter(Boolean).join('；')
    return {
      ...rawExecutive,
      fromStructured: false,
      headline: '已保留领域分析，暂不比较多空观点',
      verdictTag: debateIntegrity.debateComplete === false ? '双边辩论未完成' : '部分议题待核验',
      coreThesis: safeThesis,
      coverageNote: mergedCoverage || null,
    }
  })()

  return {
    runId: run.run_id,
    tsCode: sanitizeControlChars(run.ts_code),
    stockName,
    createdAtText: formatDate(run.created_at),
    generatedAtText: formatDate(run.brief.generated_at),
    modelName: sanitizeControlChars(run.model_name),
    snapshotState: run.snapshot_state,
    snapshotStateLabel: SNAPSHOT_STATE_LABELS[run.snapshot_state] ?? '归档状态未知',
    riskLevel: run.brief.risk_level,
    riskShortLabel: RISK_SHORT_LABELS[run.brief.risk_level] ?? run.brief.risk_level,
    riskLabel: status.riskLabel,
    evidenceLabel: status.evidenceLabel,
    evidenceCompletenessPct: Math.round(run.brief.evidence_completeness * 100),
    managerLabel: status.managerLabel,
    managerWarning: status.managerTone === 'warning' || !debateIntegrity.allowComparativeExecutive,
    finalSummary,
    executive,
    citedFacts,
    thesisPreview: conciseThesis(executive.coreThesis),
    evidenceNotes: evidenceNotes(run.snapshot ?? null, sources),
    prioritySources: sources.filter(s =>
      s.sourceId.startsWith('cninfo-body-') || s.sourceId.startsWith('financial-comparison-')),
    disclaimer: sanitizeControlChars(run.brief.disclaimer || DEFAULT_DISCLAIMER),
    hasSnapshot: run.snapshot !== null,
    scorecard,
    verdict,
    debateIntegrity,
    hasAdversarialDebate,
    debateRounds,
    legacyBull,
    legacyBear,
    managerAssessments,
    domainAssessments,
    timeline: buildTimeline(run, sources),
    sources,
    bulkMarketArchive,
    totalSourceCount,
    unresolvedSourceIds,
    snapshotDataGaps: run.snapshot ? dedupeStrings(run.snapshot.data_gaps) : [],
  }
}
