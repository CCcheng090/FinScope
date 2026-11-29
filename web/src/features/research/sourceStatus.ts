import type { StatusTone } from '../../components/ui/StatusBadge'

export interface SourceAvailabilityPresentation {
  value: string
  label: string
  tone: StatusTone
}

const knownAvailability: Record<string, Omit<SourceAvailabilityPresentation, 'value'>> = {
  available: { label: '来源可用', tone: 'positive' },
  partial: { label: '部分可用', tone: 'watch' },
  unavailable: { label: '来源不可用', tone: 'uncovered' },
  permission_denied: { label: '权限不足', tone: 'uncovered' },
  stale: { label: '数据过期', tone: 'watch' },
  not_covered: { label: '未覆盖', tone: 'uncovered' },
  invalid: { label: '数据无效', tone: 'uncovered' },
  empty: { label: '空响应', tone: 'uncovered' },
}

export function sourceAvailabilityPresentation(availability: string): SourceAvailabilityPresentation {
  return { value: availability, ...(knownAvailability[availability] ?? { label: availability, tone: 'uncovered' }) }
}
