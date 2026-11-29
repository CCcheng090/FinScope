import { describe, expect, it } from 'vitest'

import { createDataAdapter, dataAdapter, getDataAdapter, getDataMode, resetDataAdapter, setDataAdapter } from './dataBoundary'

describe('data adapter boundary', () => {
  it('uses the real API adapter by default and never fabricates unavailable facts', () => {
    expect(getDataMode({})).toBe('api')
    expect(createDataAdapter({}).kind).toBe('api')
  })

  it('allows controlled development data only through an explicit mock mode', () => {
    const adapter = createDataAdapter({ VITE_DATA_MODE: 'mock' })
    expect(adapter.kind).toBe('mock')
    expect(adapter.developmentDataNotice).toContain('开发数据')
  })

  it('allows an explicit adapter to be injected and retrieved without changing the safe default selector', () => {
    const adapter = createDataAdapter({ VITE_DATA_MODE: 'mock' })
    setDataAdapter(adapter)

    expect(getDataAdapter()).toBe(dataAdapter)
    expect(getDataAdapter()).toMatchObject({ kind: 'mock', developmentDataNotice: adapter.developmentDataNotice })

    resetDataAdapter({})
    expect(getDataAdapter().kind).toBe('api')
  })
})
