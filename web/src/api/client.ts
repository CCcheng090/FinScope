import { useAuthStore, type UserProfile } from '../app/authStore'
import type { ApiEnvelope } from '../types/api'

const defaultApiBaseUrl = '/api/v1'
const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? defaultApiBaseUrl).replace(/\/$/, '')
const safeFailureMessage = '服务暂时不可用'

let inflightRefresh: Promise<string | null> | null = null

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

export class ApiRequestError extends Error {
  constructor(message: string, public readonly code = 'request_failed') {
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

async function tryRefreshAccessToken(): Promise<string | null> {
  if (inflightRefresh !== null) {
    return inflightRefresh
  }
  inflightRefresh = (async () => {
    try {
      const response = await fetch(apiUrl('/auth/refresh'), {
        method: 'POST',
        headers: { Accept: 'application/json' },
        credentials: 'include',
      })
      if (!response.ok) {
        useAuthStore.getState().clearSession()
        return null
      }
      const payload: unknown = await response.json()
      if (
        isSuccessfulEnvelope<Record<string, unknown>>(payload)
        && typeof payload.data.access_token === 'string'
        && isUserProfile(payload.data.user)
      ) {
        useAuthStore.getState().setSession(payload.data.access_token, payload.data.user)
        return payload.data.access_token
      }
      useAuthStore.getState().clearSession()
      return null
    } catch {
      useAuthStore.getState().clearSession()
      return null
    } finally {
      inflightRefresh = null
    }
  })()
  return inflightRefresh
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
  const response = await fetch(apiUrl(path), buildInit())
  if (response.status !== 401 || path.startsWith('/auth/')) {
    return response
  }
  const refreshedToken = await tryRefreshAccessToken()
  if (!refreshedToken) {
    return response
  }
  return fetch(apiUrl(path), buildInit(refreshedToken))
}

export async function getJson<T>(path: string, parser: ResponseParser<T>, signal?: AbortSignal): Promise<T> {
  try {
    const response = await executeWithAuthRetry(path, (tokenOverride) => ({
      method: 'GET',
      headers: buildHeaders({ Accept: 'application/json' }, tokenOverride),
      credentials: 'include',
      signal,
    }))
    const payload: unknown = await response.json()
    if (!response.ok || !isSuccessfulEnvelope<unknown>(payload) || !parser(payload.data)) {
      const safeErr = extractSafeError(payload)
      if (!response.ok && safeErr) {
        throw new ApiRequestError(safeErr.message, safeErr.code)
      }
      throw new ApiRequestError(safeFailureMessage)
    }
    return payload.data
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
    const payload: unknown = await response.json()
    if (!response.ok || !isSuccessfulEnvelope<unknown>(payload) || !parser(payload.data)) {
      const safeErr = extractSafeError(payload)
      if (safeErr) {
        throw new ApiRequestError(safeErr.message, safeErr.code)
      }
      throw new ApiRequestError(safeFailureMessage)
    }
    return payload.data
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
    const payload: unknown = await response.json()
    if (!response.ok || !isSuccessfulEnvelope<unknown>(payload) || !parser(payload.data)) {
      const safeErr = extractSafeError(payload)
      if (safeErr) {
        throw new ApiRequestError(safeErr.message, safeErr.code)
      }
      throw new ApiRequestError(safeFailureMessage)
    }
    return payload.data
  } catch (error) {
    if (error instanceof ApiRequestError) throw error
    throw new ApiRequestError(safeFailureMessage)
  }
}
