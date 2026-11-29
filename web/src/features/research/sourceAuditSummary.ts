type AvailabilityItem = { availability?: unknown }

const provenanceLabels: Record<string, string> = {
  complete: '来源完整',
  partial: '来源部分完整',
  unavailable: '来源暂不可用',
  missing: '来源资料缺失',
}

const cacheLabels: Record<string, string> = {
  available: '缓存可用',
  partial: '缓存部分可用',
  unavailable: '缓存暂不可用',
  missing: '缓存缺失',
}

const availabilityLabels: Array<[string, string]> = [
  ['available', '来源可用'],
  ['partial', '部分可用'],
  ['empty', '未返回数据'],
  ['unavailable', '来源暂不可用'],
  ['permission_denied', '权限不足'],
  ['stale', '数据过期'],
  ['invalid', '数据无效'],
  ['not_covered', '未覆盖'],
]

export function provenanceAuditLabel(value: string): string {
  return provenanceLabels[value] ?? '来源状态待核查'
}

export function cacheAuditLabel(value: string): string {
  return cacheLabels[value] ?? '缓存状态待核查'
}

export function sourceAuditSummary(items: readonly AvailabilityItem[]): string {
  const counts = new Map<string, number>()
  for (const item of items) {
    const value = typeof item.availability === 'string' ? item.availability : 'not_covered'
    counts.set(value, (counts.get(value) ?? 0) + 1)
  }
  const parts = availabilityLabels.flatMap(([value, label]) => {
    const count = counts.get(value) ?? 0
    return count ? [`${count} 项${label}`] : []
  })
  const knownStates = new Set(availabilityLabels.map(([value]) => value))
  const unknownCount = [...counts.entries()]
    .filter(([value]) => !knownStates.has(value))
    .reduce((total, [, count]) => total + count, 0)
  if (unknownCount > 0) parts.push(`${unknownCount} 项状态待核查`)
  return parts.join('，') || '暂无来源核查记录'
}
