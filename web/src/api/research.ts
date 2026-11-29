import { deleteJson, getJson } from './client'
import type { ResearchRunDeletion, ResearchRunDetail, ResearchRunListItem } from '../types/api'
import { isResearchRunDeletion, isResearchRunDetail, isResearchRunList } from './parsers'

export function getResearchRuns(signal?: AbortSignal): Promise<{ items: ResearchRunListItem[] }> {
  return getJson('/research-runs', isResearchRunList, signal)
}

export function getResearchRun(runId: string, signal?: AbortSignal): Promise<ResearchRunDetail> {
  return getJson(`/research-runs/${encodeURIComponent(runId)}`, isResearchRunDetail, signal)
}

export function deleteResearchRun(runId: string): Promise<ResearchRunDeletion> {
  return deleteJson(`/research-runs/${encodeURIComponent(runId)}`, isResearchRunDeletion)
}
