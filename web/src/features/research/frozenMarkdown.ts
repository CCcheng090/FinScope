import type { ResearchRunDetail } from '../../types/api'
import { formatDate } from './format'

/** Exports only immutable DTO facts; prompts and internal reasoning never enter this projection. */
export function frozenRunMarkdown(run: ResearchRunDetail): string {
  const lines = [`# FinScope 研究简报`, '', `- 股票：${markdownText(run.name)}（${markdownText(run.ts_code)}）`, `- 生成时间：${markdownText(formatDate(run.created_at))}`, `- 模型：${markdownText(run.model_name)}`, '', '## 最终研究结论', markdownText(run.brief.final_summary), '', '## 生成时保存的评分']
  if (run.snapshot) {
    for (const [key, value] of Object.entries(run.snapshot.scorecard)) lines.push(`- ${markdownText(key)}：${markdownText(String(value))}`)
    lines.push('', '## 生成时保存的证据来源')
    for (const source of Object.values(run.snapshot.sources)) lines.push(`- ${markdownText(source.title)}（${markdownText(source.source_id)}，${markdownText(formatDate(source.published_at))}）`)
    if (run.snapshot.unresolved_source_ids.length) lines.push(`- 不可用来源快照：${run.snapshot.unresolved_source_ids.map(markdownText).join('、')}`)
  } else lines.push('- 旧简报未保存评分或证据资料')
  lines.push('', '## 可验证研究结论')
  for (const assessment of run.brief.assessments) {
    lines.push(`### ${markdownText(agentLabel(assessment.agent_name))}`, markdownText(assessment.summary))
    for (const claim of assessment.claims) lines.push(`- ${markdownText(claim)}`)
    if (assessment.uncertainties.length) lines.push(`- 待验证：${assessment.uncertainties.map(markdownText).join('；')}`)
    lines.push(`- 证据：${assessment.evidence_ids.map(markdownText).join('、') || '未保存证据标识'}`)
  }
  lines.push('', markdownText(run.brief.disclaimer))
  return lines.join('\n')
}

export function safeFrozenFilename(run: Pick<ResearchRunDetail, 'ts_code' | 'run_id'>): string {
  const clean = (value: string) => value.replace(/[^A-Za-z0-9_-]+/g, '_').replace(/^_+|_+$/g, '') || 'archive'
  return `finscope-${clean(run.ts_code)}-${clean(run.run_id)}.md`
}

function markdownText(value: string): string {
  const markdownCharacters = new Set(['\\', '`', '*', '_', '{', '}', '[', ']', '<', '>', '(', ')', '#', '+', '.', '!', '|', '~', '-'])
  return Array.from(value, (character) => {
    const code = character.codePointAt(0) ?? 0
    if (code <= 31 || code === 127) return ' '
    return markdownCharacters.has(character) ? `\\${character}` : character
  }).join('')
}

function agentLabel(name: string) {
  const labels: Record<string, string> = { manager: 'Manager · 分歧与待验证项', bull: 'Bull · 正向依据', bear: 'Bear · 风险反例', technical: '技术 Agent', fundamental: '基本面 Agent', news: '新闻 Agent' }
  return labels[name] ?? `${name} · 可验证结论`
}
