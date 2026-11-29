type SoftRiskCoverageItem = { name?: unknown; state?: unknown }
type SoftRiskCoverage = { state?: unknown; items?: unknown }

export function formatSoftRiskCoverage(value: unknown): string {
  if (!value || typeof value !== 'object') return '未覆盖'
  const coverage = value as SoftRiskCoverage
  const state = typeof coverage.state === 'string' && coverage.state ? coverage.state : '未覆盖'
  const items = Array.isArray(coverage.items) ? coverage.items as SoftRiskCoverageItem[] : []
  const itemText = items
    .filter((item) => typeof item.name === 'string' && typeof item.state === 'string')
    .map((item) => `${item.name}${item.state}`)
    .join('；')
  return itemText ? `${state}：${itemText}` : state
}
