import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { useAuthStore } from '../app/authStore'
import type { ResearchJob } from '../types/api'
import { useResearchJobStream } from './useResearchJobStream'

function makeJob(overrides: Partial<ResearchJob> = {}): ResearchJob {
  return {
    job_id: 'job-1',
    ts_code: '600519.SH',
    name: '贵州茅台',
    status: 'running',
    stage: 'running',
    run_id: null,
    notification_id: null,
    error_code: null,
    created_at: new Date().toISOString(),
    started_at: new Date().toISOString(),
    completed_at: null,
    updated_at: new Date().toISOString(),
    ...overrides,
  }
}

function sseResponse(events: ResearchJob[]) {
  const encoder = new TextEncoder()
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const job of events) {
        controller.enqueue(encoder.encode(`event: job\ndata: ${JSON.stringify(job)}\n\n`))
      }
      controller.close()
    },
  })
  return new HttpResponse(stream, {
    status: 200,
    headers: { 'Content-Type': 'text/event-stream; charset=utf-8' },
  })
}

const server = setupServer()

beforeEach(() => {
  useAuthStore.getState().reset()
  server.listen({ onUnhandledRequest: 'error' })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  useAuthStore.getState().reset()
  server.resetHandlers()
  server.close()
})

describe('useResearchJobStream', () => {
  it('completes 20 consecutive jobs over SSE with zero per-job polling calls', async () => {
    let pollCalls = 0
    let streamCalls = 0

    server.use(
      http.get(/\/api\/v1\/research-runs\/jobs\/([^/]+)\/stream$/, ({ params }) => {
        streamCalls += 1
        const jobId = String(params[0])
        return sseResponse([
          makeJob({ job_id: jobId, status: 'queued', stage: 'queued' }),
          makeJob({ job_id: jobId, status: 'running', stage: 'running' }),
          makeJob({ job_id: jobId, status: 'succeeded', stage: 'succeeded', run_id: `run-${jobId}` }),
        ])
      }),
      http.get(/\/api\/v1\/research-runs\/jobs\/[^/]+$/, () => {
        pollCalls += 1
        return HttpResponse.json({ data: makeJob(), error: null })
      }),
      http.get(/\/api\/v1\/research-runs\/jobs$/, () =>
        HttpResponse.json({ data: { items: [] }, error: null }),
      ),
    )

    const completedIds: string[] = []
    const { rerender, unmount } = renderHook(
      ({ jobId }: { jobId: string | null }) =>
        useResearchJobStream({
          tsCode: '600519.SH',
          activeJobId: jobId,
          enableRecovery: false,
          onTerminalJob: (job) => {
            completedIds.push(job.job_id)
          },
        }),
      { initialProps: { jobId: null as string | null } },
    )

    for (let i = 1; i <= 20; i += 1) {
      const id = `job-batch-${i}`
      rerender({ jobId: id })
      await waitFor(() => {
        expect(completedIds).toContain(id)
      })
    }

    unmount()
    expect(completedIds).toHaveLength(20)
    expect(streamCalls).toBe(20)
    expect(pollCalls).toBe(0)
  })

  it('fetches snapshot on SSE drop, backs off 3 times (1s/2s/4s contract), then falls back to 2.5s polling', async () => {
    let streamAttempts = 0
    let snapshotCalls = 0
    const recordedSleepDelays: number[] = []

    const realSetTimeout = globalThis.setTimeout
    vi.spyOn(globalThis, 'setTimeout').mockImplementation(((cb: TimerHandler, ms?: number, ...args: unknown[]) => {
      if (typeof ms === 'number' && [1_000, 2_000, 4_000, 2_500].includes(ms)) {
        recordedSleepDelays.push(ms)
        return realSetTimeout(cb, 5, ...args)
      }
      return realSetTimeout(cb, ms, ...args)
    }) as typeof setTimeout)

    server.use(
      http.get(/\/api\/v1\/research-runs\/jobs\/job-flaky\/stream$/, () => {
        streamAttempts += 1
        // Simulate broken SSE proxy that immediately fails with 502.
        return new HttpResponse('bad gateway', { status: 502 })
      }),
      http.get(/\/api\/v1\/research-runs\/jobs\/job-flaky$/, () => {
        snapshotCalls += 1
        // First 4 snapshots (after initial + 3 failed reconnects) are still running;
        // the 5th call (first 2.5s poll) delivers succeeded.
        const isDone = snapshotCalls >= 5
        return HttpResponse.json({
          data: makeJob({
            job_id: 'job-flaky',
            status: isDone ? 'succeeded' : 'running',
            stage: isDone ? 'succeeded' : 'running',
            run_id: isDone ? 'run-recovered' : null,
          }),
          error: null,
        })
      }),
    )

    const terminalJobs: ResearchJob[] = []
    const { result } = renderHook(() =>
      useResearchJobStream({
        tsCode: '600519.SH',
        activeJobId: 'job-flaky',
        enableRecovery: false,
        onTerminalJob: (job) => terminalJobs.push(job),
      }),
    )

    await waitFor(() => {
      expect(terminalJobs).toHaveLength(1)
    }, { timeout: 5_000 })

    // Initial SSE + 3 reconnects = 4 SSE attempts before switching to polling fallback
    expect(streamAttempts).toBe(4)
    expect(snapshotCalls).toBe(5)
    expect(recordedSleepDelays).toEqual([1_000, 2_000, 4_000, 2_500])
    expect(terminalJobs[0].run_id).toBe('run-recovered')
    expect(result.current.isActive).toBe(false)
  })

  it('recovers an in-flight job on mount/re-entry via GET /research-runs/jobs without posting', async () => {
    const methods: string[] = []
    server.use(
      http.get(/\/api\/v1\/research-runs\/jobs$/, ({ request }) => {
        methods.push(`GET:${new URL(request.url).searchParams.get('ts_code')}`)
        return HttpResponse.json({
          data: {
            items: [makeJob({ job_id: 'job-inflight-7', ts_code: '600519.SH', status: 'running', stage: 'running' })],
          },
          error: null,
        })
      }),
      http.get(/\/api\/v1\/research-runs\/jobs\/job-inflight-7\/stream$/, () =>
        sseResponse([
          makeJob({ job_id: 'job-inflight-7', status: 'running', stage: 'running' }),
          makeJob({ job_id: 'job-inflight-7', status: 'succeeded', stage: 'succeeded', run_id: 'run-7' }),
        ]),
      ),
    )

    const discovered: string[] = []
    const completed: string[] = []

    const { rerender } = renderHook(
      ({ activeJobId }: { activeJobId: string | null }) =>
        useResearchJobStream({
          tsCode: '600519.SH',
          activeJobId,
          onJobDiscovered: (job) => {
            discovered.push(job.job_id)
          },
          onTerminalJob: (job) => {
            completed.push(job.job_id)
          },
        }),
      { initialProps: { activeJobId: null as string | null } },
    )

    await waitFor(() => {
      expect(discovered).toEqual(['job-inflight-7'])
    })

    rerender({ activeJobId: 'job-inflight-7' })
    await waitFor(() => {
      expect(completed).toEqual(['job-inflight-7'])
    })
    expect(methods).toEqual(['GET:600519.SH'])
  })

  it('stops immediately on 403/404 with zero reconnects and zero polling', async () => {
    let streamCalls = 0
    let pollCalls = 0
    server.use(
      http.get(/\/api\/v1\/research-runs\/jobs\/job-404\/stream$/, () => {
        streamCalls += 1
        return HttpResponse.json({ data: null, error: { code: 'not_found', message: 'not found' } }, { status: 404 })
      }),
      http.get(/\/api\/v1\/research-runs\/jobs\/job-404$/, () => {
        pollCalls += 1
        return HttpResponse.json({ data: null, error: { code: 'not_found', message: 'not found' } }, { status: 404 })
      }),
    )

    const { result } = renderHook(() =>
      useResearchJobStream({
        tsCode: '600519.SH',
        activeJobId: 'job-404',
        enableRecovery: false,
      }),
    )

    await waitFor(() => {
      expect(result.current.connectionMode).toBe('stopped')
    })
    expect(result.current.errorStatus).toBe(404)
    expect(result.current.isActive).toBe(false)
    expect(streamCalls).toBe(1)
    expect(pollCalls).toBe(0)
  })

  it('aborts active stream and discards late events on account switch or logout', async () => {
    useAuthStore.getState().setAuthMode(true, 'cloud', 5)
    useAuthStore.getState().setSession('token-a', {
      user_id: 'user-a',
      email: 'a@example.com',
      display_name: 'A',
      role: 'user',
    })

    let aborted = false
    let pushChunk: ((text: string) => void) | null = null
    const encoder = new TextEncoder()

    server.use(
      http.get(/\/api\/v1\/research-runs\/jobs\/job-user-a\/stream$/, ({ request }) => {
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(encoder.encode(`event: job\ndata: ${JSON.stringify(makeJob({ job_id: 'job-user-a', status: 'running' }))}\n\n`))
            pushChunk = (text: string) => {
              try {
                controller.enqueue(encoder.encode(text))
              } catch {
                // Stream already closed after abort.
              }
            }
            request.signal.addEventListener('abort', () => {
              aborted = true
              try {
                controller.close()
              } catch {
                // ignore
              }
            })
          },
        })
        return new HttpResponse(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream' },
        })
      }),
    )

    const terminalJobs: ResearchJob[] = []
    const { result } = renderHook(() =>
      useResearchJobStream({
        tsCode: '600519.SH',
        activeJobId: 'job-user-a',
        enableRecovery: false,
        onTerminalJob: (job) => terminalJobs.push(job),
      }),
    )

    await waitFor(() => {
      expect(result.current.job?.job_id).toBe('job-user-a')
      expect(result.current.connectionMode).toBe('sse')
    })

    // Logout / clear session
    act(() => {
      useAuthStore.getState().clearSession()
    })

    await waitFor(() => {
      expect(aborted).toBe(true)
      expect(result.current.job).toBeNull()
      expect(result.current.connectionMode).toBe('idle')
    })

    // Attempt to push a late terminal event from old session stream
    const sendChunk = pushChunk as ((text: string) => void) | null
    sendChunk?.(`event: job\ndata: ${JSON.stringify(makeJob({ job_id: 'job-user-a', status: 'succeeded', run_id: 'run-leak' }))}\n\n`)
    await new Promise((resolve) => setTimeout(resolve, 20))
    expect(terminalJobs).toHaveLength(0)
  })

  it('enforces monotonic state progression and notifies terminal state at most once', async () => {
    server.use(
      http.get(/\/api\/v1\/research-runs\/jobs\/job-mono\/stream$/, () =>
        sseResponse([
          makeJob({ job_id: 'job-mono', status: 'running', stage: 'running' }),
          // Out-of-order regression back to queued must be ignored
          makeJob({ job_id: 'job-mono', status: 'queued', stage: 'queued' }),
          makeJob({ job_id: 'job-mono', status: 'succeeded', stage: 'succeeded', run_id: 'run-mono' }),
          // Late running / duplicate terminal after succeeded must be ignored
          makeJob({ job_id: 'job-mono', status: 'running', stage: 'running' }),
          makeJob({ job_id: 'job-mono', status: 'succeeded', stage: 'succeeded', run_id: 'run-mono' }),
        ]),
      ),
    )

    const terminalJobs: ResearchJob[] = []
    const { result } = renderHook(() =>
      useResearchJobStream({
        tsCode: '600519.SH',
        activeJobId: 'job-mono',
        enableRecovery: false,
        onTerminalJob: (job) => terminalJobs.push(job),
      }),
    )

    await waitFor(() => {
      expect(terminalJobs).toHaveLength(1)
    })
    expect(result.current.job?.status).toBe('succeeded')
    expect(result.current.job?.run_id).toBe('run-mono')
    expect(result.current.isActive).toBe(false)
  })

  it('stops polling immediately when snapshot returns non-JSON 403/404 and keeps isActive=true immediately when starting a second job', async () => {
    let snapshotCalls = 0
    server.use(
      http.get(/\/api\/v1\/research-runs\/jobs\/job-first\/stream$/, () =>
        sseResponse([
          makeJob({ job_id: 'job-first', status: 'succeeded', stage: 'succeeded', run_id: 'run-first' }),
        ]),
      ),
      http.get(/\/api\/v1\/research-runs\/jobs\/job-second\/stream$/, () =>
        new HttpResponse('upstream down', { status: 502 }),
      ),
      http.get(/\/api\/v1\/research-runs\/jobs\/job-second$/, () => {
        snapshotCalls += 1
        return new HttpResponse('<html>Forbidden</html>', {
          status: 403,
          headers: { 'Content-Type': 'text/html' },
        })
      }),
    )

    const completed: string[] = []
    const { result, rerender } = renderHook(
      ({ activeJobId }: { activeJobId: string | null }) =>
        useResearchJobStream({
          tsCode: '600519.SH',
          activeJobId,
          enableRecovery: false,
          onTerminalJob: (job) => completed.push(job.job_id),
        }),
      { initialProps: { activeJobId: 'job-first' as string | null } },
    )

    await waitFor(() => {
      expect(completed).toEqual(['job-first'])
    })

    // Start second job immediately after first job finished — must be active on the very first frame
    rerender({ activeJobId: 'job-second' })
    expect(result.current.isActive).toBe(true)

    // Snapshot returns non-JSON 403 -> must stop immediately with 0 retries
    await waitFor(() => {
      expect(result.current.connectionMode).toBe('stopped')
    })
    expect(result.current.errorStatus).toBe(403)
    expect(snapshotCalls).toBe(1)
  })
})
