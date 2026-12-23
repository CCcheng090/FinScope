import type {
  AgentOutcome,
  Assessment,
  DebateStopDetail,
  DebateVerdict,
  DebateVerdictOutcome,
} from '../../types/api'

export type DebateIntegrityStatus = 'not_applicable' | 'complete' | 'incomplete' | 'unknown'
export type DebateIntegrityTone = 'positive' | 'warning' | 'neutral'

export interface SanitizedDebateIssue {
  topic: string
  bull_claim_ids: string[]
  bear_claim_ids: string[]
  evidence_assessment: string
  verdict: DebateVerdictOutcome
  resolution_condition: string
  restricted: boolean
}

export interface DebateIntegrityReport {
  isAdversarial: boolean
  status: DebateIntegrityStatus
  debateComplete: boolean | null
  stopDetail: DebateStopDetail | null
  affectedRoles: string[]
  lastCompleteRound: number
  roundsExecuted: number
  statusLabel: string
  statusTone: DebateIntegrityTone
  stoppedReasonLabel: string
  stoppedReasonTone: DebateIntegrityTone
  bannerMessage: string | null
  allowConsensus: boolean
  allowComparativeExecutive: boolean
  restrictedIssueCount: number
  issues: SanitizedDebateIssue[]
  validBullClaimIds: Set<string>
  validBearClaimIds: Set<string>
}

const DEBATERS = ['bull_researcher', 'bear_researcher'] as const
type DebaterRole = (typeof DEBATERS)[number]

const ROLE_LABELS: Record<string, string> = {
  bull_researcher: '多方',
  bear_researcher: '空方',
}

const FAILURE_STOP_DETAILS = new Set<DebateStopDetail>([
  'invalid_output',
  'missing_node',
  'no_upstream',
  'abstained',
])

const COMPARATIVE_VERDICTS = new Set<DebateVerdictOutcome>([
  'bull_stronger',
  'bear_stronger',
  'balanced',
])

function hasLegacyInvalidMarker(assessment: Assessment): boolean {
  if (/两次未通过结构化证据契约|不能形成可验证结论/.test(assessment.summary)) {
    return true
  }
  return assessment.uncertainties.some((item) =>
    /reason_code=structured_output_invalid|structured_output_invalid/.test(item),
  )
}

function classifyDebaterAssessment(assessment: Assessment): {
  status: 'ok' | 'invalid_output' | 'abstained' | 'no_upstream'
  validClaimIds: string[]
  legacyAmbiguousEmpty: boolean
} {
  if (assessment.outcome === 'invalid_output' || Boolean(assessment.validation_code)) {
    return { status: 'invalid_output', validClaimIds: [], legacyAmbiguousEmpty: false }
  }
  if (assessment.outcome === 'abstained') {
    return { status: 'abstained', validClaimIds: [], legacyAmbiguousEmpty: false }
  }
  if (assessment.outcome === 'no_upstream') {
    return { status: 'no_upstream', validClaimIds: [], legacyAmbiguousEmpty: false }
  }

  const evidenceItems = assessment.claim_evidence ?? []
  const validClaimIds = evidenceItems
    .filter((item) => Boolean(item.claim_id) && item.evidence_ids.length > 0)
    .map((item) => item.claim_id as string)

  const hasValidClaims = validClaimIds.length > 0
    || (evidenceItems.length === 0 && assessment.claims.length > 0 && assessment.evidence_ids.length > 0)

  if (!hasValidClaims) {
    if (hasLegacyInvalidMarker(assessment)) {
      return { status: 'invalid_output', validClaimIds: [], legacyAmbiguousEmpty: false }
    }
    return { status: 'invalid_output', validClaimIds: [], legacyAmbiguousEmpty: assessment.outcome === undefined || assessment.outcome === null }
  }

  return { status: 'ok', validClaimIds, legacyAmbiguousEmpty: false }
}

export function presentAssessmentOutcomeNotice(assessment: Assessment): string | null {
  const outcome: AgentOutcome | null | undefined = assessment.outcome
  if (outcome === 'abstained') {
    return '本轮未找到可核验的反证或依据（已披露数据边界）。'
  }
  if (outcome === 'no_upstream') {
    return '上游可核验结论不足，本轮未展开立论。'
  }
  if (outcome === 'invalid_output' || hasLegacyInvalidMarker(assessment)) {
    return '本轮模型输出未通过引用校验，未形成可核验观点。'
  }
  return null
}

function buildIncompleteMessage(params: {
  stopDetail: DebateStopDetail | null
  affectedRoles: string[]
  lastCompleteRound: number
  hasValidBull: boolean
  hasValidBear: boolean
  isUnknownLegacy: boolean
}): string {
  const { stopDetail, affectedRoles, lastCompleteRound, hasValidBull, hasValidBear, isUnknownLegacy } = params
  if (isUnknownLegacy) {
    return '历史记录无法确认双边完整性，未完成双边辩论，本次不作多空比较。'
  }
  const who = affectedRoles.length > 0
    ? affectedRoles.map((role) => ROLE_LABELS[role] ?? role).join('、')
    : '双方'
  const retained: string[] = []
  if (hasValidBull) retained.push('多方观点')
  if (hasValidBear) retained.push('空方观点')
  const materials = retained.length > 0 ? `领域分析和${retained.join('、')}` : '领域分析'

  if (!stopDetail) {
    return `历史记录无法确认具体失败原因（${who}第 ${lastCompleteRound + 1} 轮缺少有效观点），未完成双边辩论。已保留${materials}，本次不作多空比较。`
  }

  const reasonMap: Record<string, string> = {
    invalid_output: '引用校验未通过',
    missing_node: '缺少有效发言记录',
    no_upstream: '缺少可用上游观点',
    abstained: '未找到可核验的反证',
  }
  const reason = reasonMap[stopDetail] ?? '未能形成有效双边发言'
  return `${who}第 ${lastCompleteRound + 1} 轮${reason}，未完成双边辩论。已保留${materials}，本次不作多空比较。`
}

function resolveStoppedReasonPresentation(params: {
  status: DebateIntegrityStatus
  verdict: DebateVerdict | null | undefined
  stopDetail: DebateStopDetail | null
}): { label: string; tone: DebateIntegrityTone } {
  const { status, verdict, stopDetail } = params
  if (status === 'unknown') {
    return { label: '历史记录无法确认双边完整性', tone: 'warning' }
  }
  if (status === 'incomplete') {
    if (stopDetail === 'invalid_output') return { label: '双边辩论未完成 · 引用校验未通过', tone: 'warning' }
    if (stopDetail === 'abstained') return { label: '双边辩论未完成 · 未找到可核验反证', tone: 'warning' }
    if (stopDetail === 'no_upstream') return { label: '双边辩论未完成 · 缺少上游观点', tone: 'warning' }
    if (stopDetail === 'missing_node') return { label: '双边辩论未完成 · 缺少发言记录', tone: 'warning' }
    return { label: '双边辩论未完成', tone: 'warning' }
  }
  if (stopDetail === 'conceded') {
    return { label: '一方明确让步结束', tone: 'positive' }
  }
  if (stopDetail === 'no_new_evidence') {
    return { label: '无新增证据结束（保留分歧）', tone: 'neutral' }
  }
  if (verdict?.stopped_reason === 'converged') {
    return { label: '双方交锋后提前结束', tone: 'positive' }
  }
  if (verdict?.stopped_reason === 'insufficient_upstream') {
    return { label: '双边辩论未完成', tone: 'warning' }
  }
  return { label: '完成既定轮次', tone: 'neutral' }
}

/**
 * Pure read-only debate integrity evaluator shared across ArchivePage,
 * DebateTheater, briefReportModel, Preview modal, HTML export, and print PDF.
 * Works on both new structured fields and legacy frozen JSON without mutation.
 */
export function evaluateDebateIntegrity(
  assessments: Assessment[],
  verdict?: DebateVerdict | null,
): DebateIntegrityReport {
  const debaterNodes = assessments.filter(
    (item) =>
      (item.agent_name === 'bull_researcher' || item.agent_name === 'bear_researcher')
      && typeof item.debate_round === 'number'
      && item.debate_round >= 1,
  )

  const isAdversarial = Boolean(verdict) || debaterNodes.length > 0
  if (!isAdversarial) {
    return {
      isAdversarial: false,
      status: 'not_applicable',
      debateComplete: null,
      stopDetail: null,
      affectedRoles: [],
      lastCompleteRound: 0,
      roundsExecuted: 0,
      statusLabel: '未启用对抗辩论',
      statusTone: 'neutral',
      stoppedReasonLabel: '',
      stoppedReasonTone: 'neutral',
      bannerMessage: null,
      allowConsensus: true,
      allowComparativeExecutive: true,
      restrictedIssueCount: 0,
      issues: [],
      validBullClaimIds: new Set(),
      validBearClaimIds: new Set(),
    }
  }

  const recordedRounds = Array.from(
    new Set(debaterNodes.map((item) => item.debate_round as number)),
  ).sort((a, b) => a - b)
  const maxRecordedRound = recordedRounds.length > 0 ? recordedRounds[recordedRounds.length - 1] : 0
  const roundsExecuted = Math.max(verdict?.rounds_completed ?? 0, maxRecordedRound, 1)

  const validBullClaimIds = new Set<string>()
  const validBearClaimIds = new Set<string>()

  // Case A: Verdict exists but no debater round assessments were persisted at all.
  if (debaterNodes.length === 0) {
    const alreadyGuardedUnknown = Boolean(
      verdict
      && verdict.stop_detail == null
      && verdict.debate_complete === false
      && verdict.stopped_reason === 'insufficient_upstream'
      && verdict.last_complete_round === 0
      && (verdict.affected_roles?.length ?? 0) === 0
      && verdict.restricted_issue_count != null,
    )
    const explicitlyIncomplete = !alreadyGuardedUnknown && (
      verdict?.debate_complete === false
      || verdict?.stopped_reason === 'insufficient_upstream'
      || (verdict?.stop_detail != null && FAILURE_STOP_DETAILS.has(verdict.stop_detail))
    )
    const status: DebateIntegrityStatus = explicitlyIncomplete ? 'incomplete' : 'unknown'
    const stopDetail = verdict?.stop_detail ?? null
    const affectedRoles = verdict?.affected_roles ? [...verdict.affected_roles] : []
    const lastCompleteRound = verdict?.last_complete_round ?? 0
    const bannerMessage = buildIncompleteMessage({
      stopDetail,
      affectedRoles,
      lastCompleteRound,
      hasValidBull: false,
      hasValidBear: false,
      isUnknownLegacy: status === 'unknown' || !stopDetail,
    })
    const neutralTopic = (idx: number) => `第 ${idx + 1} 项待核验议题（双边依据不足）`
    const neutralResolution = '需补充完整双边可核验来源与有效多空论据后重新评估。'
    let restrictedIssueCount = 0
    const issues: SanitizedDebateIssue[] = (verdict?.issues ?? []).map((issue, idx) => {
      const restricted = COMPARATIVE_VERDICTS.has(issue.verdict)
      if (restricted) restrictedIssueCount += 1
      return {
        topic: neutralTopic(idx),
        bull_claim_ids: [],
        bear_claim_ids: [],
        verdict: 'insufficient_evidence',
        evidence_assessment: bannerMessage,
        resolution_condition: neutralResolution,
        restricted,
      }
    })
    const stopPres = resolveStoppedReasonPresentation({ status, verdict, stopDetail })
    return {
      isAdversarial: true,
      status,
      debateComplete: false,
      stopDetail,
      affectedRoles,
      lastCompleteRound,
      roundsExecuted,
      statusLabel: status === 'unknown' ? '历史记录无法确认' : '未完成（缺少双边记录）',
      statusTone: 'warning',
      stoppedReasonLabel: stopPres.label,
      stoppedReasonTone: stopPres.tone,
      bannerMessage,
      allowConsensus: false,
      allowComparativeExecutive: false,
      restrictedIssueCount: Math.max(restrictedIssueCount, verdict?.restricted_issue_count ?? 0),
      issues,
      validBullClaimIds,
      validBearClaimIds,
    }
  }

  let stopDetail: DebateStopDetail | null = verdict?.stop_detail ?? null
  let affectedRoles: string[] = verdict?.affected_roles ? [...verdict.affected_roles] : []
  let lastCompleteRound = 0
  let failed = false
  let legacyAmbiguousFailure = false

  for (let roundNo = 1; roundNo <= roundsExecuted; roundNo += 1) {
    const roundFailures: Partial<Record<DebaterRole, DebateStopDetail>> = {}
    const roundClaimIds: Record<DebaterRole, string[]> = {
      bull_researcher: [],
      bear_researcher: [],
    }
    let roundHasAmbiguousEmpty = false

    for (const role of DEBATERS) {
      const matches = debaterNodes.filter((a) => a.agent_name === role && a.debate_round === roundNo)
      if (matches.length === 0) {
        roundFailures[role] = 'missing_node'
        continue
      }
      if (matches.length > 1) {
        roundFailures[role] = 'invalid_output'
        continue
      }
      const checked = classifyDebaterAssessment(matches[0])
      if (checked.status !== 'ok') {
        roundFailures[role] = checked.status
        if (checked.legacyAmbiguousEmpty) {
          roundHasAmbiguousEmpty = true
        }
        continue
      }
      roundClaimIds[role] = checked.validClaimIds
    }

    const failedRoles = DEBATERS.filter((role) => Boolean(roundFailures[role]))
    if (failedRoles.length > 0) {
      failed = true
      affectedRoles = failedRoles
      const priority: DebateStopDetail[] = ['invalid_output', 'missing_node', 'no_upstream', 'abstained']
      const picked = priority.find((code) => failedRoles.some((role) => roundFailures[role] === code)) ?? 'invalid_output'
      // For legacy records lacking explicit outcome/markers, don't fabricate a subclass.
      if (roundHasAmbiguousEmpty && picked === 'invalid_output' && !verdict?.stop_detail) {
        legacyAmbiguousFailure = true
        stopDetail = null
      } else {
        stopDetail = verdict?.stop_detail && FAILURE_STOP_DETAILS.has(verdict.stop_detail)
          ? verdict.stop_detail
          : picked
      }
      // Keep the other side's valid claims from this round for factual display (not comparative verdict).
      for (const id of roundClaimIds.bull_researcher) validBullClaimIds.add(id)
      for (const id of roundClaimIds.bear_researcher) validBearClaimIds.add(id)
      break
    }

    for (const id of roundClaimIds.bull_researcher) validBullClaimIds.add(id)
    for (const id of roundClaimIds.bear_researcher) validBearClaimIds.add(id)
    lastCompleteRound = roundNo
  }

  // Respect explicit backend failure / incomplete flags even if recorded round rows looked populated.
  if (
    !failed
    && verdict
    && (
      verdict.debate_complete === false
      || verdict.stopped_reason === 'insufficient_upstream'
      || (verdict.stop_detail != null && FAILURE_STOP_DETAILS.has(verdict.stop_detail))
    )
  ) {
    failed = true
    lastCompleteRound = Math.min(lastCompleteRound, verdict.last_complete_round ?? 0)
  }

  const debateComplete = !failed
  const status: DebateIntegrityStatus = debateComplete ? 'complete' : 'incomplete'

  const baseIncompleteBanner = !debateComplete
    ? buildIncompleteMessage({
        stopDetail,
        affectedRoles,
        lastCompleteRound,
        hasValidBull: validBullClaimIds.size > 0,
        hasValidBear: validBearClaimIds.size > 0,
        isUnknownLegacy: legacyAmbiguousFailure && affectedRoles.length === 0,
      })
    : null

  const neutralResolution = '需补充完整双边可核验来源与有效多空论据后重新评估。'
  let restrictedIssueCount = 0
  let anyIssueBilateralInvalid = false
  const issues: SanitizedDebateIssue[] = (verdict?.issues ?? []).map((issue, idx) => {
    const validBull = issue.bull_claim_ids.filter((id) => validBullClaimIds.has(id))
    const validBear = issue.bear_claim_ids.filter((id) => validBearClaimIds.has(id))
    const bilateralOk = issue.bull_claim_ids.length > 0
      && issue.bear_claim_ids.length > 0
      && validBull.length === issue.bull_claim_ids.length
      && validBear.length === issue.bear_claim_ids.length
    if (!bilateralOk) {
      anyIssueBilateralInvalid = true
    }
    const mustDowngrade = !debateComplete || !bilateralOk
    const restricted = mustDowngrade && COMPARATIVE_VERDICTS.has(issue.verdict)
    if (restricted) {
      restrictedIssueCount += 1
    }
    const fallbackNote = baseIncompleteBanner
      ?? '该议题缺少有效双边引用，已转为证据不足待核验，不作多空比较。'
    return {
      topic: mustDowngrade ? `第 ${idx + 1} 项待核验议题（双边依据不足）` : issue.topic,
      bull_claim_ids: validBull,
      bear_claim_ids: validBear,
      verdict: mustDowngrade ? 'insufficient_evidence' : issue.verdict,
      evidence_assessment: mustDowngrade ? fallbackNote : issue.evidence_assessment,
      resolution_condition: mustDowngrade ? neutralResolution : issue.resolution_condition,
      restricted,
    }
  })

  const bannerMessage = baseIncompleteBanner
    ?? (anyIssueBilateralInvalid ? '部分议题缺少有效双边引用，相关议题已转为证据不足待核验，本次不作整体多空比较。' : null)

  const allowConsensus = debateComplete
  const allowComparativeExecutive = debateComplete && !anyIssueBilateralInvalid
  const stopPres = resolveStoppedReasonPresentation({ status, verdict, stopDetail })
  const statusLabel = debateComplete
    ? (anyIssueBilateralInvalid ? '双边完成 · 部分议题缺引用' : '双边完整')
    : (stopDetail === 'abstained' ? '未完成（主动弃答）' : '未完成（缺席或校验失败）')
  const statusTone: DebateIntegrityTone = debateComplete && !anyIssueBilateralInvalid ? 'positive' : 'warning'

  return {
    isAdversarial: true,
    status,
    debateComplete,
    stopDetail,
    affectedRoles,
    lastCompleteRound,
    roundsExecuted,
    statusLabel,
    statusTone,
    stoppedReasonLabel: stopPres.label,
    stoppedReasonTone: stopPres.tone,
    bannerMessage,
    allowConsensus,
    allowComparativeExecutive,
    restrictedIssueCount: Math.max(restrictedIssueCount, verdict?.restricted_issue_count ?? 0),
    issues,
    validBullClaimIds,
    validBearClaimIds,
  }
}
