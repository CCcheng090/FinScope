import { getJson } from './client'
import type { Overview } from '../types/api'
import { isOverview } from './parsers'

export function getOverview(signal?: AbortSignal): Promise<Overview> {
  return getJson('/overview', isOverview, signal)
}
