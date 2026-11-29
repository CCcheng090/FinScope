const domainLabels: Record<string, string> = {
  event: '公告与事件',
  financial: '财务数据',
  industry: '行业分类',
  market: '行情数据',
  valuation: '估值数据',
  hard_risk: 'ST/退市核查',
}

const availabilityLabels: Record<string, string> = {
  empty: '未返回可用数据',
  invalid: '数据校验未通过',
  permission_denied: '暂无访问权限',
  rate_limited: '请求受限',
  stale: '数据已过期',
  unavailable: '来源暂不可用',
}

function presentGapClause(clause: string): string {
  const match = clause.trim().match(/^([a-z_]+)\/[^：:]+[：:]([a-z_]+)$/i)
  if (!match) return clause

  const domain = domainLabels[match[1].toLowerCase()]
  const availability = availabilityLabels[match[2].toLowerCase()]
  return domain && availability ? `${domain}：${availability}` : clause
}

/** Convert persisted provider diagnostics into short user-facing labels. */
export function presentCandidateGap(gap: string): string {
  return gap.split('；').map(presentGapClause).join('；')
}
