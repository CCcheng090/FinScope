import { describe, expect, it } from 'vitest'

import type { Assessment } from '../../types/api'
import { briefStatusPresentation } from './briefStatusPresentation'

const failedManager: Assessment = {
  agent_name: 'research_manager', stance: 'neutral', summary: '结构化结论未生成',
  claims: [], evidence_ids: [], confidence: 0,
  uncertainties: ['stage=research_manager; reason_code=structured_output_invalid; attempts=2'],
}

describe('briefStatusPresentation', () => {
  it('uses Chinese risk and distinguishes evidence coverage from manager completion', () => {
    expect(briefStatusPresentation('critical', 1, [failedManager])).toEqual({
      riskLabel: '研究风险：严重',
      evidenceLabel: '已保存结论的证据覆盖率 100%',
      managerLabel: '综合结论：未生成',
      managerTone: 'warning',
    })
  })

  it('reports a successfully generated manager conclusion', () => {
    const manager = { ...failedManager, agent_name: 'llm_synthesizer', claims: ['综合事实'], confidence: 0.7, uncertainties: [] }
    expect(briefStatusPresentation('medium', 0.82, [manager]).managerLabel).toBe('综合结论：已生成')
  })
})
