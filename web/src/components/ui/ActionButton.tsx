import { useEffect, useRef, useState } from 'react'
import { ApiRequestError } from '../../api/client'

interface ActionButtonProps { label: string; pendingLabel: string; action: () => Promise<unknown>; onSuccess?: (result: unknown) => void; showSuccessFeedback?: boolean; successFeedback?: string }

interface TypedActionOutcome { status: string; error_code: string | null }

function isTypedActionOutcome(value: unknown): value is TypedActionOutcome {
  return typeof value === 'object' && value !== null && typeof (value as { status?: unknown }).status === 'string'
}

function isSuccessfulActionOutcome(value: TypedActionOutcome): boolean {
  return ['success', 'succeeded', 'completed'].includes(value.status)
}

export function ActionButton({ label, pendingLabel, action, onSuccess, showSuccessFeedback = true, successFeedback = '操作请求已完成；请查看结果状态。' }: ActionButtonProps) {
  const [pending, setPending] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  async function submit() {
    if (pending) return
    setPending(true); setFeedback(null)
    try {
      const result = await action()
      if (isTypedActionOutcome(result) && !isSuccessfulActionOutcome(result)) {
        if (mounted.current) setFeedback(`操作未完成（${result.error_code ?? result.status}）；未修改既有研究结论，可稍后重试。`)
      } else if (mounted.current) {
        if (showSuccessFeedback) setFeedback(successFeedback)
        onSuccess?.(result)
      }
    }
    catch (error) { const code = error instanceof ApiRequestError ? error.code : 'request_failed'; if (mounted.current) setFeedback(`操作未完成（${code}）；未修改既有研究结论，可稍后重试。`) }
    finally { if (mounted.current) setPending(false) }
  }
  return <div className="action-control"><button className="quiet-button" type="button" disabled={pending} onClick={submit}>{pending ? pendingLabel : label}</button>{feedback && <small role="status">{feedback}</small>}</div>
}
