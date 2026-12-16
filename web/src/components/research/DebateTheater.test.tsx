import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import { DebateTheater } from './DebateTheater'
import type { Assessment, DebateVerdict } from '../../types/api'

afterEach(() => {
  cleanup()
})

const assessments: Assessment[] = [
  {
    agent_name: 'bull_researcher',
    stance: 'support',
    summary: '多头第一轮立论：均线多头排列且营收增长。',
    claims: ['MA5 上穿 MA20 且量比 1.6 形成短线突破结构。'],
    claim_evidence: [
      {
        claim_id: 'bull-r1-1',
        claim: 'MA5 上穿 MA20 且量比 1.6 形成短线突破结构。',
        evidence_ids: ['src-tech'],
        upstream_claim_ids: ['technical-1'],
        debate_round: 1,
        relation: 'open',
        invalidation_condition: '放量跌破 MA20 则失效。',
      },
    ],
    evidence_ids: ['src-tech'],
    uncertainties: ['持续性待验证'],
    confidence: 0.75,
    debate_round: 1,
    debate_stage: 'opening',
  },
  {
    agent_name: 'bear_researcher',
    stance: 'risk',
    summary: '空头第一轮独立立论：现金流为负叠加减持公告。',
    claims: ['经营现金流为负且持股 5% 以上股东拟减持。'],
    claim_evidence: [
      {
        claim_id: 'bear-r1-1',
        claim: '经营现金流为负且持股 5% 以上股东拟减持。',
        evidence_ids: ['src-fin', 'src-news'],
        upstream_claim_ids: ['fundamental-1', 'news-1'],
        debate_round: 1,
        relation: 'open',
        invalidation_condition: '现金流转正且减持结束则缓解。',
      },
    ],
    evidence_ids: ['src-fin', 'src-news'],
    uncertainties: ['减持进度未披露'],
    confidence: 0.8,
    debate_round: 1,
    debate_stage: 'opening',
  },
  {
    agent_name: 'bull_researcher',
    stance: 'support',
    summary: '多头第二轮回应空头质疑。',
    claims: ['承认减持存在短期压制，但营收保持 18% 增长。'],
    claim_evidence: [
      {
        claim_id: 'bull-r2-1',
        claim: '承认减持存在短期压制，但营收保持 18% 增长。',
        evidence_ids: ['src-fin', 'src-news'],
        upstream_claim_ids: ['fundamental-1', 'bear-r1-1'],
        target_claim_ids: ['bear-r1-1'],
        debate_round: 2,
        relation: 'concede',
        invalidation_condition: '若营收增速回落至个位数则支撑减弱。',
      },
    ],
    evidence_ids: ['src-fin', 'src-news'],
    uncertainties: [],
    confidence: 0.66,
    debate_round: 2,
    debate_stage: 'rebuttal',
  },
  {
    agent_name: 'bear_researcher',
    stance: 'risk',
    summary: '空头第二轮交叉反驳多头突破论点。',
    claims: ['大股东拟减持背景下的放量未必代表纯增量买盘。'],
    claim_evidence: [
      {
        claim_id: 'bear-r2-1',
        claim: '大股东拟减持背景下的放量未必代表纯增量买盘。',
        evidence_ids: ['src-tech', 'src-news'],
        upstream_claim_ids: ['news-1', 'bull-r1-1'],
        target_claim_ids: ['bull-r1-1'],
        debate_round: 2,
        relation: 'rebut',
        invalidation_condition: '减持消化完毕并站稳前高。',
      },
    ],
    evidence_ids: ['src-tech', 'src-news'],
    uncertainties: [],
    confidence: 0.82,
    debate_round: 2,
    debate_stage: 'rebuttal',
  },
]

const verdict: DebateVerdict = {
  rounds_completed: 2,
  stopped_reason: 'max_rounds',
  consensus_points: ['营收 18% 增长与大股东拟减持均为已证实事实。'],
  issues: [
    {
      topic: '放量金叉能否抵消减持与现金流压力',
      bull_claim_ids: ['bull-r1-1', 'bull-r2-1'],
      bear_claim_ids: ['bear-r1-1', 'bear-r2-1'],
      evidence_assessment: '减持公告与负现金流为硬披露事实，证据约束力更强。',
      verdict: 'bear_stronger',
      resolution_condition: '关注未来 20 个交易日减持执行与回款改善情况。',
    },
  ],
  key_watch_triggers: ['减持进展公告', '下季经营现金流'],
}

describe('DebateTheater', () => {
  it('renders structured manager verdict issues and multi-round bull/bear exchanges', () => {
    render(<DebateTheater assessments={assessments} verdict={verdict} />)

    expect(screen.getByText('裁判分议题裁决')).toBeVisible()
    expect(screen.getByText('完成 2 轮交锋')).toBeVisible()
    expect(screen.getByText('放量金叉能否抵消减持与现金流压力')).toBeVisible()
    expect(screen.getByText('空头证据更强')).toBeVisible()
    expect(screen.getByText('减持进展公告')).toBeVisible()

    expect(screen.getByText('Round 1 · 并行独立立论')).toBeVisible()
    expect(screen.getByText('Round 2 · 交叉质询与正面回应')).toBeVisible()
    expect(screen.getByText('承认边界')).toBeVisible()
    expect(screen.getByText('交叉反驳')).toBeVisible()
    expect(screen.getByText('针对 bull-r1-1')).toBeVisible()
    expect(screen.getByText('针对 bear-r1-1')).toBeVisible()
    expect(screen.getByText(/失效 \/ 证伪条件：放量跌破 MA20 则失效/)).toBeVisible()
  })
})
