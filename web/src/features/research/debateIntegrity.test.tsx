import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { isResearchRunDetail } from '../../api/parsers'
import { DebateTheater } from '../../components/research/DebateTheater'
import type { Assessment, DebateVerdict, ResearchRunDetail } from '../../types/api'
import { buildBriefReportModel } from './briefReportModel'
import { evaluateDebateIntegrity } from './debateIntegrity'
import { renderResearchHtmlDocument } from './htmlReport'

afterEach(() => {
  cleanup()
})

function makeDomainAssessments(): Assessment[] {
  return [
    {
      agent_name: 'technical_analyst',
      stance: 'neutral',
      summary: '均线走平，成交额维持高位。',
      claims: ['20 日均额维持 45 亿元以上'],
      claim_evidence: [{ claim_id: 'tech-1', claim: '20 日均额维持 45 亿元以上', evidence_ids: ['src-mkt-1'] }],
      evidence_ids: ['src-mkt-1'],
      uncertainties: [],
      confidence: 0.8,
    },
    {
      agent_name: 'fundamental_analyst',
      stance: 'neutral',
      summary: '盈利质量稳定，现金流充沛。',
      claims: ['ROE 维持 30% 以上'],
      claim_evidence: [{ claim_id: 'fund-1', claim: 'ROE 维持 30% 以上', evidence_ids: ['src-fin-1'] }],
      evidence_ids: ['src-fin-1'],
      uncertainties: [],
      confidence: 0.85,
    },
  ]
}

function makeBullRound(round: number, relation: 'open' | 'rebut' | 'concede' = round === 1 ? 'open' : 'rebut'): Assessment {
  return {
    agent_name: 'bull_researcher',
    stance: 'support',
    debate_round: round,
    debate_stage: round === 1 ? 'opening' : 'rebuttal',
    summary: `多方第 ${round} 轮立论`,
    claims: [`多方观点 R${round}`],
    claim_evidence: [
      {
        claim_id: `bull-r${round}-1`,
        claim: `多方观点 R${round}`,
        evidence_ids: ['src-fin-1'],
        upstream_claim_ids: ['fund-1'],
        debate_round: round,
        relation,
        target_claim_ids: round > 1 ? [`bear-r${round - 1}-1`] : [],
      },
    ],
    evidence_ids: ['src-fin-1'],
    uncertainties: [],
    confidence: 0.78,
  }
}

function makeBearRound(round: number, relation: 'open' | 'rebut' | 'concede' = round === 1 ? 'open' : 'rebut'): Assessment {
  return {
    agent_name: 'bear_researcher',
    stance: 'risk',
    debate_round: round,
    debate_stage: round === 1 ? 'opening' : 'rebuttal',
    summary: `空方第 ${round} 轮风控观点`,
    claims: [`空方观点 R${round}`],
    claim_evidence: [
      {
        claim_id: `bear-r${round}-1`,
        claim: `空方观点 R${round}`,
        evidence_ids: ['src-mkt-1'],
        upstream_claim_ids: ['tech-1'],
        debate_round: round,
        relation,
        target_claim_ids: round > 1 ? [`bull-r${round - 1}-1`] : [],
      },
    ],
    evidence_ids: ['src-mkt-1'],
    uncertainties: [],
    confidence: 0.72,
  }
}

function makeRun(assessments: Assessment[], verdict: DebateVerdict | null): ResearchRunDetail {
  return {
    run_id: 'run-integrity-1',
    ts_code: '600519.SH',
    name: '贵州茅台',
    scorecard_id: 'sc-1',
    model_name: 'deepseek-flash',
    prompt_version: 'debate-v3-r3@institutional_balanced',
    created_at: '2026-12-23T16:25:48',
    snapshot_state: 'valid',
    brief: {
      final_summary: '多头全面胜出，双方已达成共识。',
      risk_level: 'medium',
      evidence_completeness: 1.0,
      action: 'review',
      generated_at: '2026-12-23T16:25:48',
      disclaimer: '本简报仅供研究参考，不构成任何投资建议或交易指引。',
      event: { title: '主动发起深度研究' },
      executive_brief: {
        headline: '多头占优且双方已收敛',
        verdict_tag: '多头显著占优',
        core_thesis: '多头论据明显强于空头，双方就核心逻辑达成共识。',
        key_drivers: ['ROE 维持高位'],
        key_risks: ['渠道批价待观察'],
        scenarios: [],
        watch_checklist: ['跟踪季报'],
        coverage_note: null,
      },
      debate_verdict: verdict,
      assessments,
    },
    snapshot: {
      version: '1',
      scorecard_id: 'sc-1',
      scorecard: { score: 66.8, rating: '看多', coverage_rate: 0.85, hard_risk_triggered: false },
      sources: {
        'src-mkt-1': { source_id: 'src-mkt-1', source_type: 'market', title: '日线快照', published_at: '2026-12-23T15:00:00', excerpt: '成交额 45 亿' },
        'src-fin-1': { source_id: 'src-fin-1', source_type: 'financial', title: '财报快照', published_at: '2026-12-23T15:00:00', excerpt: 'ROE 30%' },
      },
      resolved_source_ids: ['src-mkt-1', 'src-fin-1'],
      unresolved_source_ids: [],
      data_gaps: [],
    },
  }
}

describe('debateIntegrity read-only protection across legacy and new archives', () => {
  it('detects legacy 1-sided Bear degradation falsely marked converged, strips comparative verdicts and consensus without mutating DTO', () => {
    const legacyBearDegraded: Assessment = {
      agent_name: 'bear_researcher',
      stance: 'risk',
      debate_round: 1,
      debate_stage: 'opening',
      summary: '该专业域的模型输出两次未通过结构化证据契约，不能形成可验证结论。',
      claims: [],
      claim_evidence: [],
      evidence_ids: [],
      uncertainties: ['证据不足，建议人工复核。', 'stage=bear_researcher; reason_code=structured_output_invalid; attempts=2'],
      confidence: 0,
    }
    const legacyVerdict: DebateVerdict = {
      rounds_completed: 1,
      stopped_reason: 'converged',
      consensus_points: ['虚假的多空共识'],
      issues: [
        {
          topic: '多头全面占优压倒空头',
          bull_claim_ids: ['bull-r1-1'],
          bear_claim_ids: [],
          evidence_assessment: '多头论点更有说服力。',
          verdict: 'bull_stronger',
          resolution_condition: '除非多头绝对优势被逆转',
        },
        {
          topic: '渠道批价',
          bull_claim_ids: ['bull-r1-1'],
          bear_claim_ids: [],
          evidence_assessment: '多空势均力敌。',
          verdict: 'balanced',
          resolution_condition: '观察批价',
        },
      ],
      key_watch_triggers: ['季报发布'],
    }

    const legacyManager: Assessment = {
      agent_name: 'llm_synthesizer',
      stance: 'neutral',
      summary: '多头全面胜出，双方已达成共识。',
      claims: ['ROE 维持 30% 以上'],
      claim_evidence: [{ claim_id: 'mgr-1', claim: 'ROE 维持 30% 以上', evidence_ids: ['src-fin-1'] }],
      evidence_ids: ['src-fin-1'],
      uncertainties: ['核心分歧：多头论点全面占优'],
      confidence: 0.7,
    }
    const run = makeRun([...makeDomainAssessments(), makeBullRound(1), legacyBearDegraded, legacyManager], legacyVerdict)
    const snapshotBefore = JSON.stringify(run)

    const model = buildBriefReportModel(run)
    expect(model.debateIntegrity.isAdversarial).toBe(true)
    expect(model.debateIntegrity.debateComplete).toBe(false)
    expect(model.debateIntegrity.stopDetail).toBe('invalid_output')
    expect(model.debateIntegrity.affectedRoles).toEqual(['bear_researcher'])
    expect(model.debateIntegrity.allowConsensus).toBe(false)
    expect(model.debateIntegrity.allowComparativeExecutive).toBe(false)
    expect(model.debateIntegrity.bannerMessage).toContain('空方第 1 轮引用校验未通过')
    expect(model.evidenceCompletenessPct).toBe(100)

    // Comparative verdicts & consensus must be stripped in report model and exported HTML
    expect(model.verdict?.consensusPoints).toEqual([])
    expect(model.verdict?.stoppedReasonTone).toBe('warning')
    expect(model.verdict?.issues.every((i) => i.verdict === 'insufficient_evidence')).toBe(true)
    expect(model.executive.verdictTag).toBe('双边辩论未完成')
    expect(model.executive.headline).not.toContain('多头占优')
    expect(model.managerAssessments[0]?.summary).not.toContain('多头全面胜出')
    expect(model.managerAssessments[0]?.uncertainties.join(' ')).not.toContain('多头论点全面占优')

    const html = renderResearchHtmlDocument(run, { includeDebate: true, includeSources: true })
    expect(html).toContain('已保存结论证据覆盖率')
    expect(html).toContain('多空辩论完整性')
    expect(html).toContain('空方第 1 轮引用校验未通过')
    expect(html).not.toContain('虚假的多空共识')
    expect(html).not.toContain('多头证据更强')
    expect(html).not.toContain('多空势均力敌')
    expect(html).not.toContain('证据已收敛提前结束')
    expect(html).not.toContain('多头全面胜出')
    expect(html).not.toContain('多头论点全面占优')
    expect(html).not.toContain('多头全面占优压倒空头')
    expect(html).not.toContain('除非多头绝对优势被逆转')
    expect(model.verdict?.issues[0].topic).toContain('待核验议题')
    expect(model.verdict?.issues[0].resolutionCondition).toContain('需补充完整双边可核验来源')

    // Read-only invariant: frozen DTO must remain completely unchanged
    expect(JSON.stringify(run)).toBe(snapshotBefore)

    // DebateTheater must not show green convergence or directional verdict
    render(<DebateTheater assessments={run.brief.assessments} verdict={legacyVerdict} />)
    expect(screen.getByText('双边辩论完整性提示')).toBeVisible()
    expect(screen.queryByText('虚假的多空共识')).not.toBeInTheDocument()
    expect(screen.queryByText('多头证据更强')).not.toBeInTheDocument()
    expect(screen.queryByText('证据已收敛提前结束')).not.toBeInTheDocument()
    expect(screen.getAllByText('证据不足待核验')).toHaveLength(2)
  })

  it('distinguishes explicit abstention from validation failure', () => {
    const bearAbstained: Assessment = {
      agent_name: 'bear_researcher',
      stance: 'risk',
      debate_round: 1,
      debate_stage: 'opening',
      outcome: 'abstained',
      summary: '未在现有来源中发现可核验的重大负面反证。',
      claims: [],
      claim_evidence: [],
      evidence_ids: [],
      uncertainties: ['缺少渠道库存数据'],
      confidence: 0.2,
    }
    const verdict: DebateVerdict = {
      rounds_completed: 1,
      stopped_reason: 'insufficient_upstream',
      debate_complete: false,
      stop_detail: 'abstained',
      affected_roles: ['bear_researcher'],
      last_complete_round: 0,
      consensus_points: [],
      issues: [],
      key_watch_triggers: [],
    }
    const integrity = evaluateDebateIntegrity([...makeDomainAssessments(), makeBullRound(1), bearAbstained], verdict)
    expect(integrity.debateComplete).toBe(false)
    expect(integrity.bannerMessage).toContain('未找到可核验的反证')
    expect(integrity.bannerMessage).not.toContain('引用校验未通过')
  })

  it('does NOT misclassify a legitimate 2-round converged legacy brief with valid bilateral claims', () => {
    const assessments = [
      ...makeDomainAssessments(),
      makeBullRound(1, 'open'),
      makeBearRound(1, 'open'),
      makeBullRound(2, 'concede'),
      makeBearRound(2, 'rebut'),
    ]
    const legacyConvergedVerdict: DebateVerdict = {
      rounds_completed: 2,
      stopped_reason: 'converged',
      consensus_points: ['营收与现金流均维持稳健'],
      issues: [
        {
          topic: '估值锚与渠道动销',
          bull_claim_ids: ['bull-r1-1', 'bull-r2-1'],
          bear_claim_ids: ['bear-r1-1', 'bear-r2-1'],
          evidence_assessment: '双方均给出有效依据，空方对短期批价压力论证更充分。',
          verdict: 'bear_stronger',
          resolution_condition: '观察批价企稳',
        },
      ],
      key_watch_triggers: ['批价走势'],
    }
    const run = makeRun(assessments, legacyConvergedVerdict)
    const model = buildBriefReportModel(run)

    expect(model.debateIntegrity.status).toBe('complete')
    expect(model.debateIntegrity.debateComplete).toBe(true)
    expect(model.debateIntegrity.bannerMessage).toBeNull()
    expect(model.debateIntegrity.allowConsensus).toBe(true)
    expect(model.verdict?.consensusPoints).toEqual(['营收与现金流均维持稳健'])
    expect(model.verdict?.issues[0].verdict).toBe('bear_stronger')
    expect(model.executive.fromStructured).toBe(true)
  })

  it('restricts only the unverified issue when debate is complete but one issue lacks bear citations', () => {
    const assessments = [
      ...makeDomainAssessments(),
      makeBullRound(1, 'open'),
      makeBearRound(1, 'open'),
    ]
    const verdict: DebateVerdict = {
      rounds_completed: 1,
      stopped_reason: 'max_rounds',
      debate_complete: true,
      stop_detail: 'max_rounds',
      last_complete_round: 1,
      consensus_points: ['基础事实一致'],
      issues: [
        {
          topic: '有效双边议题',
          bull_claim_ids: ['bull-r1-1'],
          bear_claim_ids: ['bear-r1-1'],
          evidence_assessment: '双边依据齐全。',
          verdict: 'bull_stronger',
          resolution_condition: '观察季报',
        },
        {
          topic: '缺少空方引用的议题',
          bull_claim_ids: ['bull-r1-1'],
          bear_claim_ids: ['bear-unknown-99'],
          evidence_assessment: '仅有多方观点。',
          verdict: 'bull_stronger',
          resolution_condition: '补充空方证据',
        },
      ],
      key_watch_triggers: [],
    }

    const integrity = evaluateDebateIntegrity(assessments, verdict)
    expect(integrity.debateComplete).toBe(true)
    expect(integrity.issues[0].verdict).toBe('bull_stronger')
    expect(integrity.issues[1].verdict).toBe('insufficient_evidence')
    expect(integrity.issues[1].bear_claim_ids).toEqual([])
    expect(integrity.restrictedIssueCount).toBe(1)
    expect(integrity.bannerMessage).toContain('部分议题缺少有效双边引用')
  })

  it('handles legacy verdict without debater records as unknown and leaves non-debate archives unaffected', () => {
    const legacyNoDebaters = evaluateDebateIntegrity(makeDomainAssessments(), {
      rounds_completed: 2,
      stopped_reason: 'max_rounds',
      consensus_points: ['旧共识'],
      issues: [
        {
          topic: '无法核实议题',
          bull_claim_ids: ['bull-old-1'],
          bear_claim_ids: ['bear-old-1'],
          evidence_assessment: '旧理由',
          verdict: 'bull_stronger',
          resolution_condition: '待核查',
        },
      ],
      key_watch_triggers: [],
    })
    expect(legacyNoDebaters.status).toBe('unknown')
    expect(legacyNoDebaters.bannerMessage).toContain('历史记录无法确认双边完整性')
    expect(legacyNoDebaters.allowConsensus).toBe(false)
    expect(legacyNoDebaters.issues[0].verdict).toBe('insufficient_evidence')

    const backendGuardedUnknown = evaluateDebateIntegrity(makeDomainAssessments(), {
      rounds_completed: 2,
      stopped_reason: 'insufficient_upstream',
      debate_complete: false,
      stop_detail: null,
      affected_roles: [],
      last_complete_round: 0,
      restricted_issue_count: 1,
      consensus_points: [],
      issues: [
        {
          topic: '第 1 项待核验议题（双边依据不足）',
          bull_claim_ids: [],
          bear_claim_ids: [],
          evidence_assessment: '历史记录无法确认双边完整性，未完成双边辩论，本次不作多空比较。',
          verdict: 'insufficient_evidence',
          resolution_condition: '需补充完整双边可核验来源与有效多空论据后重新评估。',
        },
      ],
      key_watch_triggers: [],
    })
    expect(backendGuardedUnknown.status).toBe('unknown')
    expect(backendGuardedUnknown.statusLabel).toBe('历史记录无法确认')
    expect(backendGuardedUnknown.bannerMessage).toContain('历史记录无法确认双边完整性')

    const nonDebate = evaluateDebateIntegrity(makeDomainAssessments(), null)
    expect(nonDebate.isAdversarial).toBe(false)
    expect(nonDebate.status).toBe('not_applicable')
    expect(nonDebate.bannerMessage).toBeNull()

    const skippedRound = evaluateDebateIntegrity(
      [...makeDomainAssessments(), makeBullRound(1), makeBearRound(1), makeBullRound(3), makeBearRound(3)],
      {
        rounds_completed: 3,
        stopped_reason: 'max_rounds',
        consensus_points: ['不应保留的共识'],
        issues: [],
        key_watch_triggers: [],
      },
    )
    expect(skippedRound.debateComplete).toBe(false)
    expect(skippedRound.stopDetail).toBe('missing_node')
    expect(skippedRound.lastCompleteRound).toBe(1)
    expect(skippedRound.allowConsensus).toBe(false)
  })

  it('detects missing declared round 2 and rejects mixed valid+invalid claim IDs in issues', () => {
    const round1Only = [...makeDomainAssessments(), makeBullRound(1), makeBearRound(1)]
    const declaredTwoRoundsMissingR2 = evaluateDebateIntegrity(round1Only, {
      rounds_completed: 2,
      stopped_reason: 'max_rounds',
      consensus_points: ['不应保留的共识'],
      issues: [
        {
          topic: '多头提前胜出',
          bull_claim_ids: ['bull-r1-1'],
          bear_claim_ids: ['bear-r1-1'],
          evidence_assessment: '多头优势明显',
          verdict: 'bull_stronger',
          resolution_condition: '除非多头失效',
        },
      ],
      key_watch_triggers: [],
    })
    expect(declaredTwoRoundsMissingR2.debateComplete).toBe(false)
    expect(declaredTwoRoundsMissingR2.stopDetail).toBe('missing_node')
    expect(declaredTwoRoundsMissingR2.lastCompleteRound).toBe(1)
    expect(declaredTwoRoundsMissingR2.allowConsensus).toBe(false)
    expect(declaredTwoRoundsMissingR2.issues[0].verdict).toBe('insufficient_evidence')
    expect(declaredTwoRoundsMissingR2.issues[0].topic).not.toContain('多头提前胜出')
    expect(declaredTwoRoundsMissingR2.issues[0].resolution_condition).not.toContain('除非多头失效')

    const mixedInvalidIds = evaluateDebateIntegrity(round1Only, {
      rounds_completed: 1,
      stopped_reason: 'max_rounds',
      debate_complete: true,
      stop_detail: 'max_rounds',
      last_complete_round: 1,
      consensus_points: ['基础事实一致'],
      issues: [
        {
          topic: '混入错方ID的议题',
          bull_claim_ids: ['bull-r1-1', 'bear-r1-1'],
          bear_claim_ids: ['bear-r1-1'],
          evidence_assessment: '多头更强',
          verdict: 'bull_stronger',
          resolution_condition: '除非多头走弱',
        },
        {
          topic: '混入未知ID的议题',
          bull_claim_ids: ['bull-r1-1'],
          bear_claim_ids: ['bear-r1-1', 'bear-unknown-404'],
          evidence_assessment: '空头更强',
          verdict: 'bear_stronger',
          resolution_condition: '除非空头走弱',
        },
      ],
      key_watch_triggers: [],
    })
    expect(mixedInvalidIds.debateComplete).toBe(true)
    expect(mixedInvalidIds.allowComparativeExecutive).toBe(false)
    expect(mixedInvalidIds.restrictedIssueCount).toBe(2)
    expect(mixedInvalidIds.issues[0].verdict).toBe('insufficient_evidence')
    expect(mixedInvalidIds.issues[0].bull_claim_ids).toEqual(['bull-r1-1'])
    expect(mixedInvalidIds.issues[0].topic).not.toContain('混入错方ID')
    expect(mixedInvalidIds.issues[1].verdict).toBe('insufficient_evidence')
    expect(mixedInvalidIds.issues[1].bear_claim_ids).toEqual(['bear-r1-1'])
    expect(mixedInvalidIds.issues[1].topic).not.toContain('混入未知ID')
  })

  it('validates debate_verdict issue item shapes strictly in isResearchRunDetail', () => {
    const validRun = makeRun([...makeDomainAssessments(), makeBullRound(1), makeBearRound(1)], {
      rounds_completed: 1,
      stopped_reason: 'max_rounds',
      consensus_points: [],
      issues: [
        {
          topic: '基本面验证',
          bull_claim_ids: ['bull-r1-1'],
          bear_claim_ids: ['bear-r1-1'],
          evidence_assessment: '双方有依据',
          verdict: 'balanced',
          resolution_condition: '观察季报',
        },
      ],
      key_watch_triggers: [],
    })
    expect(isResearchRunDetail(validRun)).toBe(true)

    const badBullIds = {
      ...validRun,
      brief: {
        ...validRun.brief,
        debate_verdict: {
          ...validRun.brief.debate_verdict!,
          issues: [{ ...validRun.brief.debate_verdict!.issues[0], bull_claim_ids: [123] }],
        },
      },
    }
    expect(isResearchRunDetail(badBullIds)).toBe(false)

    const badVerdictEnum = {
      ...validRun,
      brief: {
        ...validRun.brief,
        debate_verdict: {
          ...validRun.brief.debate_verdict!,
          issues: [{ ...validRun.brief.debate_verdict!.issues[0], verdict: 'bull_wins_all' }],
        },
      },
    }
    expect(isResearchRunDetail(badVerdictEnum)).toBe(false)

    const missingTopic = {
      ...validRun,
      brief: {
        ...validRun.brief,
        debate_verdict: {
          ...validRun.brief.debate_verdict!,
          issues: [{ bull_claim_ids: [], bear_claim_ids: [], evidence_assessment: 'x', verdict: 'balanced', resolution_condition: 'y' }],
        },
      },
    }
    expect(isResearchRunDetail(missingTopic)).toBe(false)
  })
})
