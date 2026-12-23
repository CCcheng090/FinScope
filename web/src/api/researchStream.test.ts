import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { http, HttpResponse } from 'msw'
import { setupServer } from 'msw/node'
import { useAuthStore } from '../app/authStore'
import type { ResearchJob } from '../types/api'
import { createSseEventParser, ResearchStreamError, streamResearchJob } from './researchStream'

function makeJob(overrides: Partial<ResearchJob> = {}): ResearchJob {
  return {
    job_id: 'job-sse-1',
    ts_code: '600519.SH',
    name: '贵州茅台',
    status: 'running',
    stage: 'running',
    run_id: null,
    notification_id: null,
    error_code: null,
    created_at: '2026-12-23T15:00:00',
    started_at: '2026-12-23T15:00:01',
    completed_at: null,
    updated_at: '2026-12-23T15:00:02',
    ...overrides,
  }
}

function makeByteStream(chunks: Uint8Array[]): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(chunk)
      }
      controller.close()
    },
  })
}

const server = setupServer()

beforeEach(() => {
  useAuthStore.getState().reset()
  server.listen({ onUnhandledRequest: 'error' })
})

afterEach(() => {
  useAuthStore.getState().reset()
  server.resetHandlers()
  server.close()
})

describe('createSseEventParser', () => {
  it('decodes multi-byte UTF-8 Chinese payloads split across byte boundaries and handles CRLF + heartbeats', () => {
    const events: Array<{ event: string; data: string }> = []
    const comments: string[] = []
    const parser = createSseEventParser(
      (event) => events.push(event),
      (comment) => comments.push(comment),
    )

    const encoder = new TextEncoder()
    const fullPayload = [
      ': keep-alive\r\n\r\n',
      `event: job\r\ndata: ${JSON.stringify(makeJob({ name: '贵州茅台·研究简报' }))}\r\n\r\n`,
      `event: job\ndata: ${JSON.stringify(makeJob({ status: 'succeeded', stage: 'succeeded', run_id: 'run-9' }))}\n\n`,
    ].join('')
    const bytes = encoder.encode(fullPayload)

    // Split every 5 bytes so multi-byte UTF-8 characters and \r\n are sliced mid-sequence.
    for (let offset = 0; offset < bytes.length; offset += 5) {
      parser.pushBytes(bytes.slice(offset, offset + 5))
    }
    parser.finish()

    expect(comments).toEqual(['keep-alive'])
    expect(events).toHaveLength(2)
    expect(events[0].event).toBe('job')
    expect(JSON.parse(events[0].data).name).toBe('贵州茅台·研究简报')
    expect(JSON.parse(events[1].data).run_id).toBe('run-9')
  })
})

describe('streamResearchJob', () => {
  it('transmits Bearer token via Authorization header only, never in query params, and refreshes once on 401', async () => {
    useAuthStore.getState().setAuthMode(true, 'cloud', 5)
    useAuthStore.getState().setSession('expired-jwt', {
      user_id: 'u-1',
      email: 'alice@example.com',
      display_name: 'Alice',
      role: 'user',
    })

    const seenUrls: string[] = []
    const seenAuthHeaders: Array<string | null> = []
    let refreshCount = 0

    const encoder = new TextEncoder()
    server.use(
      http.get(/\/api\/v1\/research-runs\/jobs\/job-sse-1\/stream$/, ({ request }) => {
        seenUrls.push(request.url)
        const auth = request.headers.get('authorization')
        seenAuthHeaders.push(auth)
        if (auth === 'Bearer expired-jwt') {
          return HttpResponse.json(
            { data: null, error: { code: 'token_expired', message: '登录已过期' } },
            { status: 401 },
          )
        }
        const stream = makeByteStream([
          encoder.encode(': keep-alive\n\n'),
          encoder.encode(`event: job\ndata: ${JSON.stringify(makeJob({ status: 'running' }))}\n\n`),
          encoder.encode(`event: job\ndata: ${JSON.stringify(makeJob({ status: 'succeeded', stage: 'succeeded', run_id: 'run-1' }))}\n\n`),
        ])
        return new HttpResponse(stream, {
          status: 200,
          headers: { 'Content-Type': 'text/event-stream; charset=utf-8' },
        })
      }),
      http.post(/\/api\/v1\/auth\/refresh$/, () => {
        refreshCount += 1
        return HttpResponse.json({
          data: {
            access_token: 'fresh-jwt',
            token_type: 'bearer',
            expires_in: 900,
            user: {
              user_id: 'u-1',
              email: 'alice@example.com',
              display_name: 'Alice',
              role: 'user',
            },
          },
          error: null,
        })
      }),
    )

    const received: ResearchJob[] = []
    let heartbeats = 0
    let opened = false

    await streamResearchJob('job-sse-1', {
      onOpen: () => { opened = true },
      onHeartbeat: () => { heartbeats += 1 },
      onJob: (job) => { received.push(job) },
    })

    expect(opened).toBe(true)
    expect(heartbeats).toBe(1)
    expect(refreshCount).toBe(1)
    expect(seenAuthHeaders).toEqual(['Bearer expired-jwt', 'Bearer fresh-jwt'])
    expect(seenUrls.every((url) => !url.includes('token') && !url.includes('expired-jwt') && !url.includes('fresh-jwt'))).toBe(true)
    expect(received.map((j) => j.status)).toEqual(['running', 'succeeded'])
    expect(received[1].run_id).toBe('run-1')
  })

  it.each([
    { status: 403, expectedCode: 'forbidden' },
    { status: 404, expectedCode: 'not_found' },
  ])('throws immediately on HTTP $status without triggering token refresh', async ({ status, expectedCode }) => {
    let refreshCalls = 0
    server.use(
      http.get(/\/api\/v1\/research-runs\/jobs\/job-deny\/stream$/, () =>
        HttpResponse.json({ data: null, error: { code: 'denied', message: 'denied' } }, { status }),
      ),
      http.post(/\/api\/v1\/auth\/refresh$/, () => {
        refreshCalls += 1
        return HttpResponse.json({ data: null, error: { code: 'no', message: 'no' } }, { status: 401 })
      }),
    )

    let caught: unknown = null
    try {
      await streamResearchJob('job-deny', { onJob: () => {} })
    } catch (error) {
      caught = error
    }

    expect(refreshCalls).toBe(0)
    expect(caught).toBeInstanceOf(ResearchStreamError)
    expect((caught as ResearchStreamError).code).toBe(expectedCode)
    expect((caught as ResearchStreamError).status).toBe(status)
  })

  it('throws stream_timeout when no chunks or heartbeats arrive within idleTimeoutMs', async () => {
    server.use(
      http.get(/\/api\/v1\/research-runs\/jobs\/job-hang\/stream$/, ({ request }) => {
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            request.signal.addEventListener('abort', () => {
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

    let caught: unknown = null
    try {
      await streamResearchJob('job-hang', {
        idleTimeoutMs: 40,
        onJob: () => {},
      })
    } catch (error) {
      caught = error
    }

    expect(caught).toBeInstanceOf(ResearchStreamError)
    expect((caught as ResearchStreamError).code).toBe('stream_timeout')
  })
})
