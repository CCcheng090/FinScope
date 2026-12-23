import { useEffect, useMemo, useRef, useState } from 'react'
import { ApiRequestError } from '../api/client'
import { getResearchJob, getResearchJobs } from '../api/research'
import { ResearchStreamError, streamResearchJob } from '../api/researchStream'
import { useAuthStore } from '../app/authStore'
import type { ResearchJob } from '../types/api'

export type ResearchStreamConnectionMode = 'idle' | 'sse' | 'reconnecting' | 'polling' | 'stopped'

export interface UseResearchJobStreamOptions {
  tsCode: string | null | undefined
  activeJobId: string | null
  onJobDiscovered?: (job: ResearchJob) => void
  onTerminalJob?: (job: ResearchJob) => void
  reconnectDelaysMs?: readonly number[]
  pollIntervalMs?: number
  idleTimeoutMs?: number
  enableRecovery?: boolean
}

export interface UseResearchJobStreamResult {
  job: ResearchJob | null
  isActive: boolean
  connectionMode: ResearchStreamConnectionMode
  stageLabel: string
  elapsedSeconds: number
  canLeaveCopy: string
  errorStatus: number | null
}

const DEFAULT_RECONNECT_DELAYS_MS: readonly number[] = [1_000, 2_000, 4_000]
const DEFAULT_POLL_INTERVAL_MS = 2_500
const DEFAULT_IDLE_TIMEOUT_MS = 35_000
const TERMINAL_STATUSES = new Set(['succeeded', 'failed'])
const ACTIVE_STATUSES = new Set(['queued', 'running'])
const MAX_CLOCK_SKEW_MS = 6 * 3600 * 1000

export const RESEARCH_CAN_LEAVE_COPY = '提交后可自由切换股票或离开当前页，完成后将自动通知并在归档中可查。'

export function presentResearchJobStage(job: ResearchJob | null): string {
  if (!job) return '正在准备研究任务'
  if (job.status === 'succeeded') return '研究简报已生成'
  if (job.status === 'failed') return '简报生成未完成'
  const stage = (job.stage || job.status || '').toLowerCase()
  if (stage === 'queued' || job.status === 'queued') {
    return '排队等待后台分析节点'
  }
  if (stage.includes('enrich') || stage.includes('refresh') || stage.includes('prepare')) {
    return '补齐行情、财报与公告证据'
  }
  if (stage.includes('debate')) {
    return '多智能体多空辩论推演中'
  }
  if (stage.includes('synth') || stage.includes('brief') || stage.includes('audit')) {
    return '研究主编综合整理与证据核查中'
  }
  return '多智能体协作分析与简报生成中'
}

function computeSessionIdentity(state: {
  authRequired: boolean
  accessToken: string | null
  user: { user_id: string } | null
}): string {
  if (!state.authRequired) return 'local'
  if (state.accessToken && state.user?.user_id) {
    return `user:${state.user.user_id}`
  }
  return 'logged_out'
}

function isTerminalStatus(status: string): boolean {
  return TERMINAL_STATUSES.has(status)
}

function isFatalAuthStatus(status?: number): boolean {
  return status === 401 || status === 403 || status === 404
}

function resolveStartTimestampMs(job: ResearchJob | null, fallbackMs: number): number {
  const raw = job?.started_at || job?.created_at
  if (!raw) return fallbackMs
  const parsed = Date.parse(raw)
  const now = Date.now()
  if (!Number.isFinite(parsed) || Math.abs(now - parsed) > MAX_CLOCK_SKEW_MS) {
    return fallbackMs
  }
  return Math.min(parsed, now)
}

function sleepWithAbort(ms: number, signal: AbortSignal): Promise<void> {
  if (ms <= 0 || signal.aborted) {
    return Promise.resolve()
  }
  return new Promise((resolve) => {
    const onAbort = () => {
      clearTimeout(timer)
      resolve()
    }
    const timer = setTimeout(() => {
      signal.removeEventListener('abort', onAbort)
      resolve()
    }, ms)
    signal.addEventListener('abort', onAbort, { once: true })
  })
}

export function useResearchJobStream(
  options: UseResearchJobStreamOptions,
): UseResearchJobStreamResult {
  const {
    tsCode,
    activeJobId,
    onJobDiscovered,
    onTerminalJob,
    reconnectDelaysMs = DEFAULT_RECONNECT_DELAYS_MS,
    pollIntervalMs = DEFAULT_POLL_INTERVAL_MS,
    idleTimeoutMs = DEFAULT_IDLE_TIMEOUT_MS,
    enableRecovery = true,
  } = options

  const authRequired = useAuthStore((state) => state.authRequired)
  const accessToken = useAuthStore((state) => state.accessToken)
  const userId = useAuthStore((state) => state.user?.user_id ?? null)
  const sessionIdentity = useMemo(
    () => computeSessionIdentity({ authRequired, accessToken, user: userId ? { user_id: userId } : null }),
    [authRequired, accessToken, userId],
  )

  const [job, setJob] = useState<ResearchJob | null>(null)
  const [connectionMode, setConnectionMode] = useState<ResearchStreamConnectionMode>('idle')
  const [errorStatus, setErrorStatus] = useState<number | null>(null)
  const [elapsedSeconds, setElapsedSeconds] = useState(0)

  const onJobDiscoveredRef = useRef(onJobDiscovered)
  const onTerminalJobRef = useRef(onTerminalJob)
  const terminalJobIdsRef = useRef<Set<string>>(new Set())
  const sessionEpochRef = useRef(0)
  const localStartMsRef = useRef<number>(Date.now())

  useEffect(() => {
    onJobDiscoveredRef.current = onJobDiscovered
  }, [onJobDiscovered])

  useEffect(() => {
    onTerminalJobRef.current = onTerminalJob
  }, [onTerminalJob])

  const delaysKey = reconnectDelaysMs.join(',')
  const parsedDelays = useMemo(
    () => (delaysKey ? delaysKey.split(',').map((item) => Number(item)) : []),
    [delaysKey],
  )

  // Tear down stale state whenever the authenticated user changes or logs out.
  useEffect(() => {
    sessionEpochRef.current += 1
    terminalJobIdsRef.current.clear()
    setJob(null)
    setConnectionMode('idle')
    setErrorStatus(null)
    setElapsedSeconds(0)
  }, [sessionIdentity])

  // Recover an in-flight research job after page reload or re-entering the workbench.
  useEffect(() => {
    if (!enableRecovery || !tsCode || activeJobId || sessionIdentity === 'logged_out') {
      return
    }

    const epoch = sessionEpochRef.current
    const expectedSession = sessionIdentity
    const controller = new AbortController()

    void getResearchJobs(tsCode, controller.signal)
      .then((list) => {
        if (controller.signal.aborted || epoch !== sessionEpochRef.current) return
        if (computeSessionIdentity(useAuthStore.getState()) !== expectedSession) return
        const inflight = list.items.find(
          (item) =>
            item.ts_code === tsCode
            && ACTIVE_STATUSES.has(item.status)
            && !terminalJobIdsRef.current.has(item.job_id),
        )
        if (!inflight) return
        setJob(inflight)
        onJobDiscoveredRef.current?.(inflight)
      })
      .catch(() => {
        // Non-blocking recovery: keep cached workbench usable if job lookup fails.
      })

    return () => {
      controller.abort()
    }
  }, [tsCode, activeJobId, sessionIdentity, enableRecovery])

  // Subscribe to real-time SSE progress with snapshot recovery, exponential backoff, and polling fallback.
  useEffect(() => {
    if (!activeJobId || sessionIdentity === 'logged_out') {
      setConnectionMode('idle')
      setErrorStatus(null)
      if (!activeJobId) {
        setJob(null)
      }
      return
    }
    if (terminalJobIdsRef.current.has(activeJobId)) {
      setConnectionMode('idle')
      return
    }

    const jobId = activeJobId
    const epoch = sessionEpochRef.current
    const expectedSession = sessionIdentity
    const controller = new AbortController()
    localStartMsRef.current = Date.now()
    setJob((prev) => (prev && prev.job_id === jobId ? prev : null))
    setErrorStatus(null)

    let localTerminal = false
    let latestStatus: string | null = null
    let latestSignature: string | null = null

    const isStale = () =>
      controller.signal.aborted
      || epoch !== sessionEpochRef.current
      || computeSessionIdentity(useAuthStore.getState()) !== expectedSession

    const applyJobUpdate = (incoming: ResearchJob): { terminal: boolean; advanced: boolean } => {
      if (isStale() || incoming.job_id !== jobId) return { terminal: false, advanced: false }
      if (localTerminal || terminalJobIdsRef.current.has(jobId)) return { terminal: true, advanced: false }
      // Monotonic progression guard: never regress from running back to queued.
      if (latestStatus === 'running' && incoming.status === 'queued') {
        return { terminal: false, advanced: false }
      }
      const nextSignature = `${incoming.status}|${incoming.stage}|${incoming.run_id ?? ''}|${incoming.error_code ?? ''}`
      const advanced = latestSignature !== null && nextSignature !== latestSignature
      latestSignature = nextSignature
      latestStatus = incoming.status
      setJob(incoming)
      if (isTerminalStatus(incoming.status)) {
        localTerminal = true
        terminalJobIdsRef.current.add(jobId)
        setConnectionMode('idle')
        controller.abort()
        onTerminalJobRef.current?.(incoming)
        return { terminal: true, advanced: true }
      }
      return { terminal: false, advanced }
    }

    const fetchSnapshotOrStop = async (): Promise<'terminal' | 'stopped' | 'continue'> => {
      try {
        const snapshot = await getResearchJob(jobId, controller.signal)
        if (isStale()) return 'stopped'
        if (applyJobUpdate(snapshot).terminal) {
          return 'terminal'
        }
        return 'continue'
      } catch (error) {
        if (isStale() || localTerminal) return 'stopped'
        if (error instanceof ApiRequestError && isFatalAuthStatus(error.status)) {
          setErrorStatus(error.status ?? null)
          setConnectionMode('stopped')
          return 'stopped'
        }
        return 'continue'
      }
    }

    const run = async () => {
      let consecutiveFailures = 0
      let pollingFallback = false

      while (!isStale() && !localTerminal) {
        if (!pollingFallback) {
          let sawHealthyProgress = false
          let eventsThisAttempt = 0
          setConnectionMode(consecutiveFailures === 0 ? 'sse' : 'reconnecting')
          try {
            await streamResearchJob(jobId, {
              idleTimeoutMs,
              signal: controller.signal,
              onOpen: () => {
                if (!isStale() && !localTerminal) {
                  setConnectionMode('sse')
                }
              },
              onHeartbeat: () => {
                if (!isStale() && !localTerminal) {
                  sawHealthyProgress = true
                  consecutiveFailures = 0
                }
              },
              onJob: (incoming) => {
                if (!isStale() && !localTerminal) {
                  eventsThisAttempt += 1
                  const outcome = applyJobUpdate(incoming)
                  if (outcome.advanced || eventsThisAttempt > 1) {
                    sawHealthyProgress = true
                    consecutiveFailures = 0
                  }
                }
              },
            })
          } catch (error) {
            if (isStale() || localTerminal) return
            if (error instanceof ResearchStreamError && isFatalAuthStatus(error.status)) {
              setErrorStatus(error.status ?? null)
              setConnectionMode('stopped')
              return
            }
          }

          if (isStale() || localTerminal) return

          // Stream dropped or timed out before terminal: fetch latest snapshot immediately.
          const snapOutcome = await fetchSnapshotOrStop()
          if (snapOutcome !== 'continue' || isStale() || localTerminal) {
            return
          }

          if (sawHealthyProgress) {
            consecutiveFailures = 0
          }
          const nextDelay = parsedDelays[consecutiveFailures]
          if (nextDelay !== undefined) {
            consecutiveFailures += 1
            setConnectionMode('reconnecting')
            await sleepWithAbort(nextDelay, controller.signal)
          } else {
            pollingFallback = true
            setConnectionMode('polling')
          }
        } else {
          await sleepWithAbort(pollIntervalMs, controller.signal)
          if (isStale() || localTerminal) return
          const pollOutcome = await fetchSnapshotOrStop()
          if (pollOutcome !== 'continue') {
            return
          }
        }
      }
    }

    void run()

    return () => {
      controller.abort()
    }
  }, [activeJobId, sessionIdentity, parsedDelays, pollIntervalMs, idleTimeoutMs])

  const effectiveJob = job && (!activeJobId || job.job_id === activeJobId) ? job : null

  const isActive = Boolean(
    activeJobId
    && connectionMode !== 'stopped'
    && !terminalJobIdsRef.current.has(activeJobId)
    && (!effectiveJob || (
      (!tsCode || effectiveJob.ts_code === tsCode)
      && ACTIVE_STATUSES.has(effectiveJob.status)
    )),
  )

  useEffect(() => {
    if (!isActive) {
      setElapsedSeconds(0)
      return
    }
    const updateElapsed = () => {
      const startedMs = resolveStartTimestampMs(effectiveJob, localStartMsRef.current)
      setElapsedSeconds(Math.max(0, Math.floor((Date.now() - startedMs) / 1000)))
    }
    updateElapsed()
    const timer = setInterval(updateElapsed, 1_000)
    return () => {
      clearInterval(timer)
    }
  }, [isActive, effectiveJob])

  return {
    job: effectiveJob,
    isActive,
    connectionMode,
    stageLabel: presentResearchJobStage(effectiveJob),
    elapsedSeconds,
    canLeaveCopy: RESEARCH_CAN_LEAVE_COPY,
    errorStatus,
  }
}
