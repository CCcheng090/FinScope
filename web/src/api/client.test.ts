import { afterEach, describe, expect, it, vi } from 'vitest'

import { getJson } from './client'

const isSafeId = (value: unknown): value is { id: string } => typeof value === 'object' && value !== null && typeof (value as { id?: unknown }).id === 'string'

const originalFetch = globalThis.fetch

afterEach(() => {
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
})
