import { useAuthStore, type UserProfile } from '../app/authStore'
import type { ApiEnvelope } from '../types/api'

const defaultApiBaseUrl = '/api/v1'
const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? defaultApiBaseUrl).replace(/\/$/, '')
const safeFailureMessage = '服务暂时不可用'

interface InflightRefresh {
  generation: number
  token: string | null
  userId: string | null
  controller: AbortController
  promise: Promise<string | null>
}

let inflightRefresh: InflightRefresh | null = null
let activeAuthTransition: Promise<unknown> | null = null

export async function runSerializedAuthMutation<T>(fn: () => Promise<T>): Promise<T> {
  const prevTransition = activeAuthTransition
  const run = async (): Promise<T> => {
    if (prevTransition) {
      try {
        await prevTransition
      } catch {
        // Previous auth transition failure must not block the next login/logout.
      }
    }
    if (inflightRefresh) {
      const pending = inflightRefresh
      pending.controller.abort()
      try {
        await pending.promise
      } catch {
        // Ignore aborted refresh errors before starting login/register/logout.
      }
    }
    return fn()
  }

  const currentPromise = run()
  activeAuthTransition = currentPromise
  try {
    return await currentPromise
  } finally {
    if (activeAuthTransition === currentPromise) {
      activeAuthTransition = null
    }
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function hasSafeErrorShape(value: unknown): boolean {
  return value === null || (isRecord(value) && typeof value.code === 'string' && typeof value.message === 'string')
}

function isSuccessfulEnvelope<T>(value: unknown): value is ApiEnvelope<T> & { data: T } {
  return isRecord(value)
    && Object.hasOwn(value, 'data')
    && Object.hasOwn(value, 'error')
    && value.data !== null
    && value.error === null
    && hasSafeErrorShape(value.error)
}

function extractSafeError(payload: unknown): { code: string; message: string } | null {
  if (
    isRecord(payload)
    && isRecord(payload.error)
    && typeof payload.error.code === 'string'
    && typeof payload.error.message === 'string'
    && payload.error.message.trim().length > 0
  ) {
    return { code: payload.error.code, message: payload.error.message }
  }
  return null
}

function apiUrl(path: string) {
  const url = `${apiBaseUrl}${path}`
  // Browsers may fetch a relative same-origin URL directly. Resolving it here
  // keeps that deployment boundary while also allowing Node-based UI tests.
  return apiBaseUrl.startsWith('/') && typeof window !== 'undefined'
    ? new URL(url, window.location.origin).toString()
    : url
}

export function resolveApiUrl(path: string): string {
  return apiUrl(path)
}

export class ApiRequestError extends Error {
  constructor(
    message: string,
    public readonly code = 'request_failed',
    public readonly status?: number,
  ) {
    super(message)
    this.name = 'ApiRequestError'
  }
}

export type ResponseParser<T> = (value: unknown) => value is T

function isBriefQuota(value: unknown): boolean {
  return isRecord(value)
    && typeof value.total === 'number'
    && typeof value.used === 'number'
    && typeof value.reserved === 'number'
    && (value.remaining === null || typeof value.remaining === 'number')
    && typeof value.unlimited === 'boolean'
}

function isUserProfile(value: unknown): value is UserProfile {
  return isRecord(value)
    && typeof value.user_id === 'string'
    && typeof value.email === 'string'
    && typeof value.display_name === 'string'
    && (value.role === 'user' || value.role === 'admin')
    && (value.brief_quota === undefined || isBriefQuota(value.brief_quota))
}

function isSameSession(
  expectedGeneration: number,
  expectedToken: string | null,
  expectedUserId: string | null,
): boolean {
  const current = useAuthStore.getState()
  return (
    current.sessionGeneration === expectedGeneration
    && current.accessToken === expectedToken
    && (current.user?.user_id ?? null) === expectedUserId
  )
}

async function tryRefreshAccessToken(
  expectedGeneration: number,
  expectedToken: string | null,
  expectedUserId: string | null,
): Promise<string | null> {
  if (activeAuthTransition) {
    try {
      await activeAuthTransition
    } catch {
      // Ignore failed transition; re-check session state below.
    }
  }
  if (!isSameSession(expectedGeneration, expectedToken, expectedUserId)) {
    return null
  }
  if (
    inflightRefresh !== null
    && inflightRefresh.generation === expectedGeneration
    && inflightRefresh.token === expectedToken
    && inflightRefresh.userId === expectedUserId
  ) {
    return inflightRefresh.promise
  }

  const controller = new AbortController()
  const entry: InflightRefresh = {
    generation: expectedGeneration,
    token: expectedToken,
    userId: expectedUserId,
    controller,
    promise: Promise.resolve(null),
  }

  entry.promise = (async () => {
    try {
      const response = await fetch(apiUrl('/auth/refresh'), {
        method: 'POST',
        headers: { Accept: 'application/json' },
        credentials: 'include',
        signal: controller.signal,
      })
      if (controller.signal.aborted || !isSameSession(expectedGeneration, expectedToken, expectedUserId)) {
        return null
      }
      if (!response.ok) {
        useAuthStore.getState().clearSession()
        return null
      }
      const payload: unknown = await response.json()
      if (controller.signal.aborted || !isSameSession(expectedGeneration, expectedToken, expectedUserId)) {
        return null
      }
      if (
        isSuccessfulEnvelope<Record<string, unknown>>(payload)
        && typeof payload.data.access_token === 'string'
        && isUserProfile(payload.data.user)
        && (expectedUserId === null || payload.data.user.user_id === expectedUserId)
      ) {
        useAuthStore.getState().applyRefreshedSession(payload.data.access_token, payload.data.user)
        return payload.data.access_token
      }
      useAuthStore.getState().clearSession()
      return null
    } catch {
      if (!controller.signal.aborted && isSameSession(expectedGeneration, expectedToken, expectedUserId)) {
        useAuthStore.getState().clearSession()
      }
      return null
    } finally {
      if (inflightRefresh === entry) {
        inflightRefresh = null
      }
    }
  })()

  inflightRefresh = entry
  return entry.promise
}

function buildHeaders(base: Record<string, string>, tokenOverride?: string | null): Record<string, string> {
  const token = tokenOverride !== undefined ? tokenOverride : useAuthStore.getState().accessToken
  if (!token) return base
  return { ...base, Authorization: `Bearer ${token}` }
}

async function executeWithAuthRetry(
  path: string,
  buildInit: (tokenOverride?: string | null) => RequestInit,
): Promise<Response> {
  const startState = useAuthStore.getState()
  const startGeneration = startState.sessionGeneration
  const startToken = startState.accessToken
  const startUserId = startState.user?.user_id ?? null

  const firstInit = buildInit(startToken)
  const response = await fetch(apiUrl(path), firstInit)
  if (response.status !== 401 || path.startsWith('/auth/')) {
    return response
  }

  const currentAfter401 = useAuthStore.getState()
  // Another concurrent request for the same user/session already rotated the token; reuse it once.
  if (
    currentAfter401.sessionGeneration === startGeneration
    && (currentAfter401.user?.user_id ?? null) === startUserId
    && currentAfter401.accessToken !== null
    && currentAfter401.accessToken !== startToken
  ) {
    if (firstInit.signal?.aborted) {
      throw new DOMException('Aborted', 'AbortError')
    }
    return fetch(apiUrl(path), buildInit(currentAfter401.accessToken))
  }

  if (!isSameSession(startGeneration, startToken, startUserId)) {
    return response
  }
  const refreshedToken = await tryRefreshAccessToken(startGeneration, startToken, startUserId)
  if (!refreshedToken) {
    const postRefreshState = useAuthStore.getState()
    if (
      postRefreshState.sessionGeneration === startGeneration
      && (postRefreshState.user?.user_id ?? null) === startUserId
      && postRefreshState.accessToken !== null
      && postRefreshState.accessToken !== startToken
    ) {
      if (firstInit.signal?.aborted) {
        throw new DOMException('Aborted', 'AbortError')
      }
      return fetch(apiUrl(path), buildInit(postRefreshState.accessToken))
    }
    return response
  }
  const currentAfter = useAuthStore.getState()
  if (
    currentAfter.sessionGeneration !== startGeneration
    || currentAfter.accessToken !== refreshedToken
    || (startUserId !== null && currentAfter.user?.user_id !== startUserId)
  ) {
    return response
  }
  if (firstInit.signal?.aborted) {
    throw new DOMException('Aborted', 'AbortError')
  }
  return fetch(apiUrl(path), buildInit(refreshedToken))
}

export async function fetchWithAuthRetry(
  path: string,
  init: Omit<RequestInit, 'headers'> & { headers?: Record<string, string> } = {},
): Promise<Response> {
  const { headers = {}, credentials = 'include', ...rest } = init
  return executeWithAuthRetry(path, (tokenOverride) => ({
    ...rest,
    headers: buildHeaders(headers, tokenOverride),
    credentials,
  }))
}

async function parseJsonSafely(response: Response): Promise<{ ok: boolean; payload: unknown }> {
  try {
    return { ok: true, payload: await response.json() }
  } catch {
    return { ok: false, payload: null }
  }
}

export async function getJson<T>(path: string, parser: ResponseParser<T>, signal?: AbortSignal): Promise<T> {
  try {
    const response = await executeWithAuthRetry(path, (tokenOverride) => ({
      method: 'GET',
      headers: buildHeaders({ Accept: 'application/json' }, tokenOverride),
      credentials: 'include',
      signal,
    }))
    const parsed = await parseJsonSafely(response)
    if (!response.ok || !parsed.ok || !isSuccessfulEnvelope<unknown>(parsed.payload) || !parser(parsed.payload.data)) {
      const safeErr = parsed.ok ? extractSafeError(parsed.payload) : null
      if (!response.ok && safeErr) {
        throw new ApiRequestError(safeErr.message, safeErr.code, response.status)
      }
      throw new ApiRequestError(safeFailureMessage, 'request_failed', response.ok ? undefined : response.status)
    }
    return parsed.payload.data
  } catch (error) {
    if (error instanceof ApiRequestError) throw error
    // Do not forward proxy HTML, raw response bodies, or parser details to UI.
    throw new ApiRequestError(safeFailureMessage)
  }
}

export async function postJson<T>(path: string, parser: ResponseParser<T>, body?: unknown): Promise<T> {
  try {
    const baseHeaders: Record<string, string> = body === undefined
      ? { Accept: 'application/json' }
      : { Accept: 'application/json', 'Content-Type': 'application/json' }
    const response = await executeWithAuthRetry(path, (tokenOverride) => ({
      method: 'POST',
      headers: buildHeaders(baseHeaders, tokenOverride),
      credentials: 'include',
      body: body === undefined ? undefined : JSON.stringify(body),
    }))
    const parsed = await parseJsonSafely(response)
    if (!response.ok || !parsed.ok || !isSuccessfulEnvelope<unknown>(parsed.payload) || !parser(parsed.payload.data)) {
      const safeErr = parsed.ok ? extractSafeError(parsed.payload) : null
      if (safeErr) {
        throw new ApiRequestError(safeErr.message, safeErr.code, response.ok ? undefined : response.status)
      }
      throw new ApiRequestError(safeFailureMessage, 'request_failed', response.ok ? undefined : response.status)
    }
    return parsed.payload.data
  } catch (error) {
    if (error instanceof ApiRequestError) throw error
    throw new ApiRequestError(safeFailureMessage)
  }
}

export async function deleteJson<T>(path: string, parser: ResponseParser<T>): Promise<T> {
  try {
    const response = await executeWithAuthRetry(path, (tokenOverride) => ({
      method: 'DELETE',
      headers: buildHeaders({ Accept: 'application/json' }, tokenOverride),
      credentials: 'include',
    }))
    const parsed = await parseJsonSafely(response)
    if (!response.ok || !parsed.ok || !isSuccessfulEnvelope<unknown>(parsed.payload) || !parser(parsed.payload.data)) {
      const safeErr = parsed.ok ? extractSafeError(parsed.payload) : null
      if (safeErr) {
        throw new ApiRequestError(safeErr.message, safeErr.code, response.ok ? undefined : response.status)
      }
      throw new ApiRequestError(safeFailureMessage, 'request_failed', response.ok ? undefined : response.status)
    }
    return parsed.payload.data
  } catch (error) {
    if (error instanceof ApiRequestError) throw error
    throw new ApiRequestError(safeFailureMessage)
  }
}
