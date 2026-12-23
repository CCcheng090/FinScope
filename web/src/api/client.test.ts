import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useAuthStore } from '../app/authStore'
import { loginWithPassword, logoutSession } from './auth'
import { ApiRequestError, getJson } from './client'

const isSafeId = (value: unknown): value is { id: string } => typeof value === 'object' && value !== null && typeof (value as { id?: unknown }).id === 'string'

const originalFetch = globalThis.fetch

beforeEach(() => {
  useAuthStore.getState().reset()
})

afterEach(() => {
  useAuthStore.getState().reset()
  vi.restoreAllMocks()
  globalThis.fetch = originalFetch
})

describe('getJson', () => {
  it.each([
    ['empty response', new Response('', { status: 502, headers: { 'content-type': 'application/json' } })],
    ['HTML failure', new Response('<html>upstream detail</html>', { status: 502, headers: { 'content-type': 'text/html' } })],
    ['malformed JSON', new Response('{not valid', { status: 200, headers: { 'content-type': 'application/json' } })],
    ['valid JSON with no envelope fields', new Response('{}', { status: 200, headers: { 'content-type': 'application/json' } })],
    ['valid JSON with missing data', new Response(JSON.stringify({ error: null }), { status: 200, headers: { 'content-type': 'application/json' } })],
    ['valid JSON with malformed error', new Response(JSON.stringify({ data: null, error: 'raw upstream detail' }), { status: 502, headers: { 'content-type': 'application/json' } })],
  ])('throws only a sanitized ApiRequestError for %s', async (_name, response) => {
    globalThis.fetch = vi.fn().mockResolvedValue(response)

    await expect(getJson('/overview', isSafeId)).rejects.toMatchObject({
      name: 'ApiRequestError', code: 'request_failed', message: '服务暂时不可用',
    })
  })

  it('uses the same-origin API prefix by default', async () => {
    const fetchSpy = vi.fn().mockResolvedValue(new Response(JSON.stringify({ data: { id: 'safe' }, error: null }), {
      status: 200, headers: { 'content-type': 'application/json' },
    }))
    globalThis.fetch = fetchSpy

    await expect(getJson('/overview', isSafeId)).resolves.toEqual({ id: 'safe' })
    expect(fetchSpy).toHaveBeenCalledWith('http://localhost:5173/api/v1/overview', expect.objectContaining({ method: 'GET' }))
  })

  it.each([403, 404])('preserves HTTP %i status on non-JSON proxy error responses', async (status) => {
    globalThis.fetch = vi.fn().mockResolvedValue(
      new Response('<html>denied</html>', { status, headers: { 'content-type': 'text/html' } }),
    )

    let caught: unknown = null
    try {
      await getJson('/research-runs/jobs/job-x', isSafeId)
    } catch (error) {
      caught = error
    }

    expect(caught).toBeInstanceOf(ApiRequestError)
    expect((caught as ApiRequestError).status).toBe(status)
    expect((caught as ApiRequestError).message).toBe('服务暂时不可用')
  })

  it('prevents an in-flight 401 refresh from overwriting or clearing a newer session after account switch or logout', async () => {
    useAuthStore.getState().setAuthMode(true, 'cloud', 5)
    useAuthStore.getState().setSession('token-a-expired', {
      user_id: 'user-a',
      email: 'a@example.com',
      display_name: 'A',
      role: 'user',
    })

    let resolveRefresh!: (res: Response) => void
    const refreshDeferred = new Promise<Response>((resolve) => {
      resolveRefresh = resolve
    })

    globalThis.fetch = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/auth/refresh')) {
        return refreshDeferred
      }
      return Promise.resolve(new Response(JSON.stringify({ data: null, error: { code: 'token_expired', message: '过期' } }), {
        status: 401,
        headers: { 'content-type': 'application/json' },
      }))
    })

    const requestA = getJson('/protected', isSafeId).catch((err: unknown) => err)
    await new Promise((resolve) => setTimeout(resolve, 10))

    // Switch to User B while User A's /auth/refresh is still in flight
    useAuthStore.getState().setSession('token-b-fresh', {
      user_id: 'user-b',
      email: 'b@example.com',
      display_name: 'B',
      role: 'user',
    })

    // Old refresh resolves with User A's token — must NOT overwrite User B!
    resolveRefresh(new Response(JSON.stringify({
      data: {
        access_token: 'token-a-refreshed',
        token_type: 'bearer',
        expires_in: 900,
        user: { user_id: 'user-a', email: 'a@example.com', display_name: 'A', role: 'user' },
      },
      error: null,
    }), { status: 200, headers: { 'content-type': 'application/json' } }))

    const errA = await requestA
    expect(errA).toBeInstanceOf(ApiRequestError)
    expect(useAuthStore.getState().accessToken).toBe('token-b-fresh')
    expect(useAuthStore.getState().user?.user_id).toBe('user-b')
  })

  it('does not clear a newly logged-in session when an older user refresh fails with 401', async () => {
    useAuthStore.getState().setAuthMode(true, 'cloud', 5)
    useAuthStore.getState().setSession('token-a-expired', {
      user_id: 'user-a',
      email: 'a@example.com',
      display_name: 'A',
      role: 'user',
    })

    let resolveRefresh!: (res: Response) => void
    const refreshDeferred = new Promise<Response>((resolve) => {
      resolveRefresh = resolve
    })

    globalThis.fetch = vi.fn().mockImplementation((input: RequestInfo | URL) => {
      const url = String(input)
      if (url.endsWith('/auth/refresh')) {
        return refreshDeferred
      }
      return Promise.resolve(new Response(JSON.stringify({ data: null, error: { code: 'token_expired', message: '过期' } }), {
        status: 401,
        headers: { 'content-type': 'application/json' },
      }))
    })

    const requestA = getJson('/protected', isSafeId).catch((err: unknown) => err)
    await new Promise((resolve) => setTimeout(resolve, 10))

    useAuthStore.getState().setSession('token-b-fresh', {
      user_id: 'user-b',
      email: 'b@example.com',
      display_name: 'B',
      role: 'user',
    })

    resolveRefresh(new Response(JSON.stringify({ data: null, error: { code: 'refresh_failed', message: 'failed' } }), {
      status: 401,
      headers: { 'content-type': 'application/json' },
    }))

    await requestA
    expect(useAuthStore.getState().accessToken).toBe('token-b-fresh')
    expect(useAuthStore.getState().user?.user_id).toBe('user-b')
  })

  it('aborts and serializes in-flight /auth/refresh before /auth/logout or /auth/login starts', async () => {
    useAuthStore.getState().setAuthMode(true, 'cloud', 5)
    useAuthStore.getState().setSession('token-a-expired', {
      user_id: 'user-a',
      email: 'a@example.com',
      display_name: 'A',
      role: 'user',
    })

    const timeline: string[] = []
    let refreshAborted = false

    globalThis.fetch = vi.fn().mockImplementation((input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      if (url.endsWith('/auth/refresh')) {
        timeline.push('refresh:start')
        return new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener('abort', () => {
            refreshAborted = true
            timeline.push('refresh:aborted')
            reject(new DOMException('Aborted', 'AbortError'))
          }, { once: true })
        })
      }
      if (url.endsWith('/auth/logout')) {
        timeline.push('logout:start')
        return Promise.resolve(new Response(JSON.stringify({ data: { logged_out: true }, error: null }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        }))
      }
      if (url.endsWith('/auth/login')) {
        timeline.push('login:start')
        return Promise.resolve(new Response(JSON.stringify({
          data: {
            access_token: 'token-b',
            token_type: 'bearer',
            expires_in: 900,
            user: { user_id: 'user-b', email: 'b@example.com', display_name: 'B', role: 'user' },
          },
          error: null,
        }), { status: 200, headers: { 'content-type': 'application/json' } }))
      }
      return Promise.resolve(new Response(JSON.stringify({ data: null, error: { code: 'token_expired', message: '过期' } }), {
        status: 401,
        headers: { 'content-type': 'application/json' },
      }))
    })

    const reqA = getJson('/protected', isSafeId).catch((err: unknown) => err)
    await new Promise((resolve) => setTimeout(resolve, 10))

    await logoutSession()
    await loginWithPassword({ email: 'b@example.com', password: 'Password123!' })
    await reqA

    expect(refreshAborted).toBe(true)
    expect(timeline).toEqual(['refresh:start', 'refresh:aborted', 'logout:start', 'login:start'])
  })

  it('reuses a newly refreshed token once for a concurrent 401 in the same session generation', async () => {
    useAuthStore.getState().setAuthMode(true, 'cloud', 5)
    useAuthStore.getState().setSession('token-v1', {
      user_id: 'user-a',
      email: 'a@example.com',
      display_name: 'A',
      role: 'user',
    })

    let releaseSecond401!: () => void
    const second401Gate = new Promise<void>((resolve) => {
      releaseSecond401 = resolve
    })
    let refreshCount = 0

    globalThis.fetch = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input)
      const headers = new Headers(init?.headers)
      const auth = headers.get('authorization')

      if (url.endsWith('/auth/refresh')) {
        refreshCount += 1
        return new Response(JSON.stringify({
          data: {
            access_token: 'token-v2',
            token_type: 'bearer',
            expires_in: 900,
            user: { user_id: 'user-a', email: 'a@example.com', display_name: 'A', role: 'user' },
          },
          error: null,
        }), { status: 200, headers: { 'content-type': 'application/json' } })
      }
      if (url.endsWith('/late-stream') && auth === 'Bearer token-v1') {
        await second401Gate
        return new Response(JSON.stringify({ data: null, error: { code: 'token_expired', message: '过期' } }), {
          status: 401,
          headers: { 'content-type': 'application/json' },
        })
      }
      if (auth === 'Bearer token-v1') {
        return new Response(JSON.stringify({ data: null, error: { code: 'token_expired', message: '过期' } }), {
          status: 401,
          headers: { 'content-type': 'application/json' },
        })
      }
      return new Response(JSON.stringify({ data: { id: url.endsWith('/late-stream') ? 'stream-ok' : 'first-ok' }, error: null }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    })

    const lateReq = getJson('/late-stream', isSafeId)
    const firstReq = getJson('/first', isSafeId)
    expect(await firstReq).toEqual({ id: 'first-ok' })
    expect(useAuthStore.getState().accessToken).toBe('token-v2')

    // Now the late 401 from /late-stream arrives after token-v1 was already rotated to token-v2.
    releaseSecond401()
    expect(await lateReq).toEqual({ id: 'stream-ok' })
    expect(refreshCount).toBe(1)
  })
})
