import type { Assessment, DebateRelation } from '../../types/api'

const agentNames: Record<string, string> = {
  technical_analyst: '技术结论',
  fundamental_analyst: '基本面结论',
  news_event_analyst: '新闻结论',
  bull_researcher: 'Bull 正向依据',
  bear_researcher: 'Bear 风险反例',
  llm_synthesizer: 'Manager 综合结论',
}

export interface ClaimLineageNode {
  claimId: string
  claim: string
  agentName: string
  agentLabel: string
  evidenceCount: number
  debateRound?: number | null
  relation?: DebateRelation | null
  targetClaimIds?: string[]
  parents: ClaimLineageNode[]
}

export interface ClaimLineageViewModel {
  legacy: boolean
  items: ClaimLineageNode[]
  byId: Map<string, ClaimLineageNode>
}

export function buildClaimLineage(assessments: Assessment[]): ClaimLineageViewModel {
  const drafts: Array<Omit<ClaimLineageNode, 'parents'> & { upstreamClaimIds: string[] }> = []
  const counters = new Map<string, number>()
  for (const assessment of assessments) {
    for (const finding of assessment.claim_evidence ?? []) {
      if (!finding.claim_id) continue
      const number = (counters.get(assessment.agent_name) ?? 0) + 1
      counters.set(assessment.agent_name, number)
      const round = finding.debate_round ?? assessment.debate_round ?? null
      const roundPrefix = round ? `R${round} ` : ''
      drafts.push({
        claimId: finding.claim_id,
        claim: finding.claim,
        agentName: assessment.agent_name,
        agentLabel: `${roundPrefix}${agentNames[assessment.agent_name] ?? '研究结论'} ${number}`,
        evidenceCount: finding.evidence_ids.length,
        debateRound: round,
        relation: finding.relation ?? null,
        targetClaimIds: finding.target_claim_ids ?? [],
        upstreamClaimIds: Array.from(new Set([...(finding.upstream_claim_ids ?? []), ...(finding.target_claim_ids ?? [])])),
      })
    }
  }
  if (drafts.length === 0) return { legacy: true, items: [], byId: new Map() }

  const byId = new Map<string, ClaimLineageNode>()
  for (const draft of drafts) byId.set(draft.claimId, { ...draft, parents: [] })
  for (const draft of drafts) {
    const node = byId.get(draft.claimId)
    if (node) node.parents = draft.upstreamClaimIds.flatMap((claimId) => {
      const parent = byId.get(claimId)
      return parent ? [parent] : []
    })
  }
  return {
    legacy: false,
    items: drafts.flatMap((draft) => {
      const node = byId.get(draft.claimId)
      return node && ['bull_researcher', 'bear_researcher'].includes(node.agentName) ? [node] : []
    }),
    byId,
  }
}
