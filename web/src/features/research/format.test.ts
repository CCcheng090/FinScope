import { describe, expect, it } from 'vitest'

import { displayValuationMultiple } from './format'

describe('displayValuationMultiple', () => {
  it('distinguishes a loss-making negative PE from an unavailable metric', () => {
    expect(displayValuationMultiple(-410.67)).toBe('亏损，不适用')
    expect(displayValuationMultiple(undefined)).toBe('—')
    expect(displayValuationMultiple(undefined, { summary: true })).toBe('当前暂无可靠数据')
  })
})
