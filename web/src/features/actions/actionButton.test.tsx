import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ActionButton } from '../../components/ui/ActionButton'

describe('ActionButton', () => {
  it('does not run until a user click, then disables a duplicate submit while pending', async () => {
    let release: (() => void) | undefined
    const action = vi.fn(() => new Promise<void>((resolve) => { release = resolve }))
    const user = userEvent.setup()
    render(<ActionButton label="手动缓存扫描" pendingLabel="扫描中" action={action} />)

    expect(action).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: '手动缓存扫描' }))
    expect(action).toHaveBeenCalledTimes(1)
    expect(screen.getByRole('button', { name: '扫描中' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: '扫描中' }))
    expect(action).toHaveBeenCalledTimes(1)
    await act(async () => { release?.() })
  })

  it.each(['failed', 'unavailable', 'skipped'])('does not report %s action outcomes as success', async (status) => {
    const onSuccess = vi.fn()
    const user = userEvent.setup()
    render(<ActionButton label="执行操作" pendingLabel="处理中" action={() => Promise.resolve({ operation: 'cache_scan', status, error_code: 'safe_code', details: {} })} onSuccess={onSuccess} />)

    await user.click(screen.getByRole('button', { name: '执行操作' }))
    expect(await screen.findByRole('status')).toHaveTextContent(`safe_code`)
    expect(screen.getByRole('status')).not.toHaveTextContent('操作请求已完成')
    expect(onSuccess).not.toHaveBeenCalled()
  })
})
