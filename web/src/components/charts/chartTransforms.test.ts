import { describe, expect, it } from 'vitest'

import { aggregateBars, aShareCandleTone, aShareIntradayTickLabel, calculateVwap, isAshareContinuousTradingTime, previousCloseForSession, selectLatestCalendarYear, toAshareWallClockTimestamp } from './chartTransforms'

const bars = [
  { traded_at: '2026-07-20T00:00:00', open: 10, high: 11, low: 9, close: 10, volume: 100 },
  { traded_at: '2026-07-21T00:00:00', open: 10, high: 14, low: 10, close: 13, volume: 200 },
]

describe('chart transforms', () => {
  it('aggregates cached daily bars into a calendar week OHLCV candle', () => {
    expect(aggregateBars(bars, 'week')).toEqual([
      { traded_at: '2026-07-21T00:00:00', open: 10, high: 14, low: 9, close: 13, volume: 300 },
    ])
  })

  it('calculates VWAP from cached intraday typical prices and volumes', () => {
    expect(calculateVwap(bars)).toEqual([10, 11.56])
  })

  it('uses only the closest real daily close before the intraday session', () => {
    expect(previousCloseForSession([...bars, { traded_at: '2026-07-24T00:00:00', open: 13, high: 14, low: 12, close: 13.5, volume: 50 }], '2026-07-24')).toBe(13)
  })

  it('keeps cached intraday timestamps in A-share wall-clock time and rejects non-trading intervals', () => {
    const timestamp = toAshareWallClockTimestamp('2026-07-25T09:31:00')

    expect(new Date(timestamp * 1000).toISOString()).toBe('2026-07-25T09:31:00.000Z')
    expect(aShareIntradayTickLabel(timestamp)).toBe('09:31')
    expect(isAshareContinuousTradingTime('2026-07-25T09:30:00')).toBe(true)
    expect(isAshareContinuousTradingTime('2026-07-25T11:30:00')).toBe(true)
    expect(isAshareContinuousTradingTime('2026-07-25T12:00:00')).toBe(false)
    expect(isAshareContinuousTradingTime('2026-07-25T13:00:00')).toBe(true)
    expect(isAshareContinuousTradingTime('2026-07-25T15:00:00')).toBe(true)
    expect(isAshareContinuousTradingTime('2026-07-25T15:01:00')).toBe(false)
  })

  it('uses the previous close to color one-price limit bars', () => {
    const previous = { open: 20, high: 20.2, low: 19.5, close: 19.72 }

    expect(aShareCandleTone({ open: 17.75, high: 17.75, low: 17.75, close: 17.75 }, previous)).toBe('down')
    expect(aShareCandleTone({ open: 21.69, high: 21.69, low: 21.69, close: 21.69 }, previous)).toBe('up')
  })

  it('keeps ordinary candles based on their open-to-close body', () => {
    const previous = { open: 20, high: 21, low: 19, close: 20 }

    expect(aShareCandleTone({ open: 21, high: 22, low: 20, close: 20.5 }, previous)).toBe('down')
    expect(aShareCandleTone({ open: 19, high: 21, low: 18, close: 20.5 }, previous)).toBe('up')
    expect(aShareCandleTone({ open: 20, high: 21, low: 19, close: 20 }, previous)).toBe('flat')
  })

  it('shows only the trailing calendar year while retaining earlier bars for indicator calculation', () => {
    const history = [
      { traded_at: '2025-07-23T00:00:00', close: 10 },
      { traded_at: '2025-07-24T00:00:00', close: 11 },
      { traded_at: '2025-12-31T00:00:00', close: 12 },
      { traded_at: '2026-07-24T00:00:00', close: 13 },
    ]

    expect(selectLatestCalendarYear(history).map((bar) => bar.traded_at)).toEqual([
      '2025-07-24T00:00:00', '2025-12-31T00:00:00', '2026-07-24T00:00:00',
    ])
  })
})
