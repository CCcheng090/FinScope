import { describe, expect, it } from 'vitest'

import { dailyChangePresentation, movingAverageInsights, toChartDate } from './stockKlinePresentation'

describe('toChartDate', () => {
  it('keeps the ISO separator required by Lightweight Charts v5', () => {
    expect(toChartDate('2026-07-24T00:00:00')).toBe('2026-07-24')
  })
})

describe('movingAverageInsights', () => {
  it('explains the latest cached close against each available moving average without calling an LLM', () => {
    expect(movingAverageInsights({ close: 5.92, ma5: 6.3, ma20: 7.97, ma60: 7.43 })).toEqual([
      '最新收盘 5.92，低于 MA5、MA20、MA60。',
      '均线排列：MA20 > MA60 > MA5；仅描述缓存指标，不构成交易建议。',
    ])
  })

  it('does not fabricate an interpretation for unavailable averages', () => {
    expect(movingAverageInsights({ close: 5.92, ma5: null, ma20: null, ma60: null })).toEqual([
      '均线数据不足，当前仅展示已缓存的真实日线。',
    ])
  })
})

describe('dailyChangePresentation', () => {
  it('calculates the latest daily change from two cached closing prices', () => {
    expect(dailyChangePresentation([{ close: 6.27 }, { close: 5.92 }])).toEqual({ label: '-5.58%', tone: 'down' })
  })

  it('does not estimate a daily change when the previous cached close is unavailable', () => {
    expect(dailyChangePresentation([{ close: 5.92 }])).toEqual({ label: '涨跌幅未覆盖', tone: 'uncovered' })
  })
})
