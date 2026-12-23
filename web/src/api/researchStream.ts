import type { ResearchJob } from '../types/api'
import { fetchWithAuthRetry } from './client'
import { isResearchJob } from './parsers'

export type ResearchStreamErrorCode =
  | 'unauthorized'
  | 'forbidden'
  | 'not_found'
  | 'stream_timeout'
  | 'stream_error'
  | 'network_error'

export class ResearchStreamError extends Error {
  constructor(
    message: string,
    public readonly code: ResearchStreamErrorCode,
    public readonly status?: number,
  ) {
    super(message)
    this.name = 'ResearchStreamError'
  }
}

export interface SseEvent {
  event: string
  data: string
}

export interface SseEventParser {
  pushBytes: (chunk: Uint8Array) => void
  pushText: (chunk: string) => void
  finish: () => void
}

export function createSseEventParser(
  onEvent: (event: SseEvent) => void,
  onComment?: (comment: string) => void,
): SseEventParser {
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let pendingCarriageReturn = false
  let eventType = ''
  let dataLines: string[] = []

  const dispatchCurrentEvent = () => {
    if (dataLines.length === 0) {
      eventType = ''
      return
    }
    const payload: SseEvent = {
      event: eventType || 'message',
      data: dataLines.join('\n'),
    }
    eventType = ''
    dataLines = []
    onEvent(payload)
  }

  const processLine = (line: string) => {
    if (line === '') {
      dispatchCurrentEvent()
      return
    }
    if (line.startsWith(':')) {
      onComment?.(line.slice(1).trim())
      return
    }
    const colonIndex = line.indexOf(':')
    const field = colonIndex === -1 ? line : line.slice(0, colonIndex)
    let value = colonIndex === -1 ? '' : line.slice(colonIndex + 1)
    if (value.startsWith(' ')) {
      value = value.slice(1)
    }
    if (field === 'event') {
      eventType = value
    } else if (field === 'data') {
      dataLines.push(value)
    }
  }

  const pushText = (chunk: string) => {
    if (!chunk) return
    let text = chunk
    if (pendingCarriageReturn) {
      pendingCarriageReturn = false
      if (text.startsWith('\n')) {
        text = text.slice(1)
      }
      processLine(buffer)
      buffer = ''
    }

    let start = 0
    for (let i = 0; i < text.length; i += 1) {
      const ch = text[i]
      if (ch === '\n') {
        buffer += text.slice(start, i)
        processLine(buffer)
        buffer = ''
        start = i + 1
      } else if (ch === '\r') {
        buffer += text.slice(start, i)
        if (i + 1 < text.length) {
          processLine(buffer)
          buffer = ''
          if (text[i + 1] === '\n') {
            i += 1
          }
          start = i + 1
        } else {
          pendingCarriageReturn = true
          start = text.length
        }
      }
    }
    if (start < text.length) {
      buffer += text.slice(start)
    }
  }

  const pushBytes = (chunk: Uint8Array) => {
    if (chunk.byteLength === 0) return
    pushText(decoder.decode(chunk, { stream: true }))
  }

  const finish = () => {
    const trailing = decoder.decode()
    if (trailing) {
      pushText(trailing)
    }
    if (pendingCarriageReturn) {
      pendingCarriageReturn = false
      processLine(buffer)
      buffer = ''
    } else if (buffer.length > 0) {
      processLine(buffer)
      buffer = ''
    }
    dispatchCurrentEvent()
  }

  return { pushBytes, pushText, finish }
}

export interface StreamResearchJobOptions {
  onJob: (job: ResearchJob) => void
  onOpen?: () => void
  onHeartbeat?: () => void
  signal?: AbortSignal
  idleTimeoutMs?: number
}

const DEFAULT_IDLE_TIMEOUT_MS = 35_000

function isAbortError(error: unknown): boolean {
  return (
    (error instanceof DOMException && error.name === 'AbortError')
    || (error instanceof Error && error.name === 'AbortError')
  )
}

export async function streamResearchJob(
  jobId: string,
  options: StreamResearchJobOptions,
): Promise<void> {
  const { onJob, onOpen, onHeartbeat, signal, idleTimeoutMs = DEFAULT_IDLE_TIMEOUT_MS } = options
  if (signal?.aborted) {
    return
  }

  const internalController = new AbortController()
  let timedOut = false
  let idleTimer: ReturnType<typeof setTimeout> | null = null

  const clearIdleTimer = () => {
    if (idleTimer !== null) {
      clearTimeout(idleTimer)
      idleTimer = null
    }
  }

  const resetIdleTimer = () => {
    clearIdleTimer()
    if (idleTimeoutMs > 0) {
      idleTimer = setTimeout(() => {
        timedOut = true
        internalController.abort()
      }, idleTimeoutMs)
    }
  }

  const handleCallerAbort = () => {
    internalController.abort()
  }
  signal?.addEventListener('abort', handleCallerAbort, { once: true })

  let reader: ReadableStreamDefaultReader<Uint8Array> | null = null

  try {
    resetIdleTimer()
    const path = `/research-runs/jobs/${encodeURIComponent(jobId)}/stream`
    const response = await fetchWithAuthRetry(path, {
      method: 'GET',
      headers: {
        Accept: 'text/event-stream',
        'Cache-Control': 'no-cache',
      },
      signal: internalController.signal,
    })

    if (signal?.aborted) {
      return
    }
    if (timedOut) {
      throw new ResearchStreamError('实时进度连接超时', 'stream_timeout')
    }
    if (response.status === 401) {
      throw new ResearchStreamError('登录状态已过期，请重新登录', 'unauthorized', 401)
    }
    if (response.status === 403) {
      throw new ResearchStreamError('当前账号无权查看该研究任务', 'forbidden', 403)
    }
    if (response.status === 404) {
      throw new ResearchStreamError('研究任务不存在或不可访问', 'not_found', 404)
    }
    if (!response.ok) {
      throw new ResearchStreamError('实时进度连接失败', 'stream_error', response.status)
    }

    onOpen?.()

    const parser = createSseEventParser(
      (sseEvent) => {
        if (sseEvent.event !== 'job' && sseEvent.event !== 'message') {
          return
        }
        try {
          const parsed: unknown = JSON.parse(sseEvent.data)
          if (isResearchJob(parsed)) {
            onJob(parsed)
          }
        } catch {
          // Ignore malformed SSE payload rather than breaking the UI.
        }
      },
      () => {
        onHeartbeat?.()
      },
    )

    if (response.body && typeof response.body.getReader === 'function') {
      reader = response.body.getReader()
      while (!internalController.signal.aborted) {
        resetIdleTimer()
        const { done, value } = await reader.read()
        if (done) {
          break
        }
        if (value) {
          parser.pushBytes(value)
        }
      }
      if (!internalController.signal.aborted) {
        parser.finish()
      }
    } else {
      const text = await response.text()
      if (!internalController.signal.aborted) {
        parser.pushText(text)
        parser.finish()
      }
    }

    if (timedOut && !signal?.aborted) {
      throw new ResearchStreamError('实时进度流长时间无响应', 'stream_timeout')
    }
  } catch (error) {
    if (signal?.aborted) {
      return
    }
    if (timedOut) {
      throw new ResearchStreamError('实时进度流长时间无响应', 'stream_timeout')
    }
    if (error instanceof ResearchStreamError) {
      throw error
    }
    if (isAbortError(error)) {
      return
    }
    throw new ResearchStreamError('实时进度连接中断', 'network_error')
  } finally {
    clearIdleTimer()
    signal?.removeEventListener('abort', handleCallerAbort)
    if (reader) {
      try {
        await reader.cancel()
      } catch {
        // Reader may already be closed or errored.
      }
    }
  }
}
