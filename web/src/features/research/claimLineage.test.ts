import { describe, expect, it } from 'vitest'

import type { Assessment } from '../../types/api'
import { buildClaimLineage } from './claimLineage'

const assessments: Assessment[] = [
  {
    agent_name: 'technical_analyst', stance: 'neutral', summary: '趋势结论',
    claims: ['趋势结论'], evidence_ids: ['market-1'], uncertainties: [], confidence: 0.8,
    claim_evidence: [{ claim_id: 'technical-1', claim: '趋势结论', evidence_ids: ['market-1'], upstream_claim_ids: [] }],
  },
  {
    agent_name: 'fundamental_analyst', stance: 'neutral', summary: '估值结论',
    claims: ['估值结论'], evidence_ids: ['financial-1'], uncertainties: [], confidence: 0.7,
    claim_evidence: [{ claim_id: 'fundamental-1', claim: '估值结论', evidence_ids: ['financial-1'], upstream_claim_ids: [] }],
  },
  {
    agent_name: 'bull_researcher', stance: 'support', summary: '正向论据',
    claims: ['正向论据'], evidence_ids: ['market-1', 'financial-1'], uncertainties: [], confidence: 0.7,
    claim_evidence: [{ claim_id: 'bull-1', claim: '正向论据', evidence_ids: ['market-1', 'financial-1'], upstream_claim_ids: ['technical-1', 'fundamental-1'] }],
  },
  {
    agent_name: 'bear_researcher', stance: 'risk', summary: '风险反例',
    claims: ['风险反例'], evidence_ids: ['market-1', 'financial-1'], uncertainties: [], confidence: 0.7,
    claim_evidence: [{ claim_id: 'bear-1', claim: '风险反例', evidence_ids: ['market-1', 'financial-1'], upstream_claim_ids: ['bull-1', 'technical-1'] }],
  },
]

describe('buildClaimLineage', () => {
  it('resolves Bear parents to the Bull and domain claims with Chinese labels', () => {
    const result = buildClaimLineage(assessments)

    expect(result.legacy).toBe(false)
    expect(result.byId.get('bear-1')?.parents.map((item) => [item.claimId, item.agentLabel])).toEqual([
      ['bull-1', 'Bull 正向依据 1'],
      ['technical-1', '技术结论 1'],
    ])
  })

  it('marks assessments without claim IDs as a legacy archive instead of fabricating links', () => {
    const legacy = assessments.map((assessment) => ({ ...assessment, claim_evidence: undefined }))

    const result = buildClaimLineage(legacy)

    expect(result.legacy).toBe(true)
    expect(result.items).toEqual([])
  })
})
