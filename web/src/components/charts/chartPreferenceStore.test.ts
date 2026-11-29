import { beforeEach, describe, expect, it } from 'vitest'

import { defaultIndicatorParameters, useChartPreferenceStore } from './chartPreferenceStore'

describe('chartPreferenceStore', () => {
  beforeEach(() => useChartPreferenceStore.getState().reset())

  it('keeps indicator parameters locally per stock code', () => {
    useChartPreferenceStore.getState().update('002156.SZ', { ema: [8, 13, 21, 55, 144, 169, 288, 338], boll: { period: 34, multiplier: 2.5 } })

    expect(useChartPreferenceStore.getState().forStock('002156.SZ').ema).toEqual([8, 13, 21, 55, 144, 169, 288, 338])
    expect(useChartPreferenceStore.getState().forStock('002156.SZ').boll).toEqual({ period: 34, multiplier: 2.5 })
    expect(useChartPreferenceStore.getState().forStock('600519.SH')).toEqual(defaultIndicatorParameters)
  })

  it('rejects invalid MACD parameter order instead of persisting it', () => {
    useChartPreferenceStore.getState().update('002156.SZ', { macd: { fast: 26, slow: 12, signal: 9 } })

    expect(useChartPreferenceStore.getState().forStock('002156.SZ').macd).toEqual(defaultIndicatorParameters.macd)
  })

  it('rejects non-increasing EMA or an out-of-range BOLL multiplier', () => {
    useChartPreferenceStore.getState().update('002156.SZ', { ema: [8, 13, 13, 55, 144, 169, 288, 338], boll: { period: 20, multiplier: 9 } })

    expect(useChartPreferenceStore.getState().forStock('002156.SZ').ema).toEqual(defaultIndicatorParameters.ema)
    expect(useChartPreferenceStore.getState().forStock('002156.SZ').boll).toEqual(defaultIndicatorParameters.boll)
  })
})
