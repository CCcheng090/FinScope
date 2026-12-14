import { deleteJson, getJson } from './client'
import type { ResearchJob, ResearchJobList, ResearchRunDeletion, ResearchRunDetail, ResearchRunListItem } from '../types/api'
import { isResearchJob, isResearchJobList, isResearchRunDeletion, isResearchRunDetail, isResearchRunList } from './parsers'

export function getResearchRuns(signal?: AbortSignal): Promise<{ items: ResearchRunListItem[] }> {
  return getJson('/research-runs', isResearchRunList, signal)
}

export function getResearchRun(runId: string, signal?: AbortSignal): Promise<ResearchRunDetail> {
  return getJson(`/research-runs/${encodeURIComponent(runId)}`, isResearchRunDetail, signal)
}

export function deleteResearchRun(runId: string): Promise<ResearchRunDeletion> {
  return deleteJson(`/research-runs/${encodeURIComponent(runId)}`, isResearchRunDeletion)
}

export function getResearchJobs(tsCode?: string, signal?: AbortSignal): Promise<ResearchJobList> {
  const suffix = tsCode ? `?ts_code=${encodeURIComponent(tsCode)}` : ''
  return getJson(`/research-runs/jobs${suffix}`, isResearchJobList, signal)
}

export function getResearchJob(jobId: string, signal?: AbortSignal): Promise<ResearchJob> {
  return getJson(`/research-runs/jobs/${encodeURIComponent(jobId)}`, isResearchJob, signal)
}
