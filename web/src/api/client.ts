import type { ApiEnvelope } from '../types/api'

const defaultApiBaseUrl = '/api/v1'
const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? defaultApiBaseUrl).replace(/\/$/, '')
const safeFailureMessage = '服务暂时不可用'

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

export async function getJson<T>(path: string, parser: ResponseParser<T>, signal?: AbortSignal): Promise<T> {
  try {
    const response = await fetch(apiUrl(path), {
      method: 'GET',
      headers: { Accept: 'application/json' },
      signal,
    })
    const payload: unknown = await response.json()
    if (!response.ok || !isSuccessfulEnvelope<unknown>(payload) || !parser(payload.data)) {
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
    const response = await fetch(apiUrl(path), {
      method: 'POST',
      headers: body === undefined ? { Accept: 'application/json' } : { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
    const payload: unknown = await response.json()
    if (!response.ok || !isSuccessfulEnvelope<unknown>(payload) || !parser(payload.data)) {
      const code = isRecord(payload) && isRecord(payload.error) && typeof payload.error.code === 'string' ? payload.error.code : 'request_failed'
      throw new ApiRequestError(safeFailureMessage, code)
    }
    return payload.data
  } catch (error) {
    if (error instanceof ApiRequestError) throw error
    throw new ApiRequestError(safeFailureMessage)
  }
}

export async function deleteJson<T>(path: string, parser: ResponseParser<T>): Promise<T> {
  try {
    const response = await fetch(apiUrl(path), {
      method: 'DELETE',
      headers: { Accept: 'application/json' },
    })
    const payload: unknown = await response.json()
    if (!response.ok || !isSuccessfulEnvelope<unknown>(payload) || !parser(payload.data)) {
      const code = isRecord(payload) && isRecord(payload.error) && typeof payload.error.code === 'string' ? payload.error.code : 'request_failed'
      throw new ApiRequestError(safeFailureMessage, code)
    }
    return payload.data
  } catch (error) {
    if (error instanceof ApiRequestError) throw error
    throw new ApiRequestError(safeFailureMessage)
  }
}
