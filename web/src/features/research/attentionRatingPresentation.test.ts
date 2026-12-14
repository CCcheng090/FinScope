import { describe, expect, it } from 'vitest'

import { attentionRatingPresentation, attentionRatingSegments } from './attentionRatingPresentation'

describe('attentionRatingPresentation', () => {
  it('uses the backend 5-tier rating with A-share red-up green-down colors without recalculating from score', () => {
    const bull = attentionRatingPresentation('看多', 38)
    expect(bull.label).toBe('看多')
    expect(bull.tone).toBe('bull')
    expect(bull.color).toBe('#F26368')

    const strongBull = attentionRatingPresentation('strong_bull', 82)
    expect(strongBull.label).toBe('强烈看多')
    expect(strongBull.tone).toBe('strong_bull')
    expect(strongBull.color).toBe('#CF2A34')
  })

  it('pins the gauge pointer to the left dark-green bear segment when risk rules force strong_bear', () => {
    const presentation = attentionRatingPresentation('强烈看空', 88)

    expect(presentation.color).toBe('#0F7B4B')
    expect(presentation.needleAngle).toBeGreaterThan(140)
    expect(presentation.needleAngle).toBeLessThan(180)
  })

  it('preserves legacy v2 archived rating labels mapped onto the 5-tier A-share palette', () => {
    const legacy = attentionRatingPresentation('适度关注', 65)
    expect(legacy.label).toBe('适度关注')
    expect(legacy.tone).toBe('bull')
    expect(legacy.color).toBe('#F26368')

    const legacyAvoid = attentionRatingPresentation('谨慎规避', 20)
    expect(legacyAvoid.label).toBe('谨慎规避')
    expect(legacyAvoid.tone).toBe('strong_bear')
    expect(legacyAvoid.color).toBe('#0F7B4B')
  })

  it('exposes five accessible A-share rating segments from left green bear to right red bull', () => {
    expect(attentionRatingSegments).toEqual([
      expect.objectContaining({ label: '强烈看空', rangeLabel: '0–24 分', color: '#0F7B4B' }),
      expect.objectContaining({ label: '看空', rangeLabel: '25–44 分', color: '#2CB67D' }),
      expect.objectContaining({ label: '中立', rangeLabel: '45–54 分', color: '#94A3B8' }),
      expect.objectContaining({ label: '看多', rangeLabel: '55–74 分', color: '#F26368' }),
      expect.objectContaining({ label: '强烈看多', rangeLabel: '75–100 分', color: '#CF2A34' }),
    ])
  })
})
