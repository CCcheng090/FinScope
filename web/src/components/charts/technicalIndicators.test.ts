import { describe, expect, it } from 'vitest'

import { calculateBoll, calculateEma, calculateKdj, calculateMacd, calculateSma } from './technicalIndicators'

const bars = Array.from({ length: 30 }, (_, index) => ({
  open: 10 + index * 0.2,
  high: 11 + index * 0.2,
  low: 9 + index * 0.2,
  close: 10 + index * 0.2,
  volume: 1000 + index,
}))

describe('technical indicators', () => {
  it('calculates EMA from cached closing prices without provider data', () => {
    expect(calculateEma([{ close: 10 }, { close: 12 }, { close: 11 }], 2)).toEqual([10, 11.33, 11.11])
  })

  it('keeps MA unavailable until its selected period has enough cached closes', () => {
    expect(calculateSma([{ close: 10 }, { close: 12 }, { close: 11 }], 2)).toEqual([null, 11, 11.5])
  })

  it('calculates MACD and KDJ only from complete cached bars', () => {
    expect(calculateMacd(bars, { fast: 12, slow: 26, signal: 9 }).at(-1)).toMatchObject({
      dif: expect.any(Number), dea: expect.any(Number), histogram: expect.any(Number),
    })
    expect(calculateKdj(bars, { period: 9, kSmooth: 3, dSmooth: 3 }).at(-1)).toMatchObject({
      k: expect.any(Number), d: expect.any(Number), j: expect.any(Number),
    })
  })

  it('does not invent KDJ values when the cached history is too short', () => {
    expect(calculateKdj(bars.slice(0, 8), { period: 9, kSmooth: 3, dSmooth: 3 })).toEqual([])
  })

  it('keeps BOLL unavailable until the complete cache window exists', () => {
    expect(calculateBoll(bars.slice(0, 2), { period: 3, multiplier: 2 })).toEqual([null, null])
    expect(calculateBoll(bars.slice(0, 3), { period: 3, multiplier: 2 }).at(-1)).toMatchObject({
      middle: expect.any(Number), upper: expect.any(Number), lower: expect.any(Number),
    })
  })
})
