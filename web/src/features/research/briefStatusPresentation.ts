import type { Assessment } from '../../types/api'

const riskLabels: Record<string, string> = {
  low: '研究风险：较低',
  medium: '研究风险：中等',
  high: '研究风险：较高',
  critical: '研究风险：严重',
}

export function briefStatusPresentation(riskLevel: string, evidenceCompleteness: number, managers: Assessment[]) {
  const managerFailed = managers.some((item) => item.uncertainties.some((value) => value.includes('reason_code=structured_output_invalid')))
  const managerGenerated = managers.some((item) => item.agent_name === 'llm_synthesizer' && item.confidence > 0)
  return {
    riskLabel: riskLabels[riskLevel] ?? `研究风险：${riskLevel}`,
    evidenceLabel: `已保存结论的证据覆盖率 ${Math.round(evidenceCompleteness * 100)}%`,
    managerLabel: managerGenerated ? '综合结论：已生成' : '综合结论：未生成',
    managerTone: managerFailed ? 'warning' : managerGenerated ? 'success' : 'default',
  }
}
