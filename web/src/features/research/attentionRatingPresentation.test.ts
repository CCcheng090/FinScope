import { describe, expect, it } from 'vitest'

import { attentionRatingPresentation, attentionRatingSegments } from './attentionRatingPresentation'

describe('attentionRatingPresentation', () => {
  it('uses the backend rating as the visual tone without recalculating it from the score', () => {
    const presentation = attentionRatingPresentation('适度关注', 38)

    expect(presentation.label).toBe('适度关注')
    expect(presentation.tone).toBe('attention')
    expect(presentation.color).toBe('#5876D8')
  })

  it('pins the gauge pointer to the backend rating segment when score was capped by risk rules', () => {
    const presentation = attentionRatingPresentation('谨慎规避', 88)

    expect(presentation.needleAngle).toBeGreaterThan(100)
    expect(presentation.needleAngle).toBeLessThan(180)
  })

  it('exposes four accessible rating segments with their actual score thresholds', () => {
    expect(attentionRatingSegments).toEqual([
      expect.objectContaining({ label: '谨慎规避', rangeLabel: '0–39 分', color: '#D65A67' }),
      expect.objectContaining({ label: '观望', rangeLabel: '40–59 分', color: '#D89B2B' }),
      expect.objectContaining({ label: '适度关注', rangeLabel: '60–79 分', color: '#5876D8' }),
      expect.objectContaining({ label: '强烈关注', rangeLabel: '80–100 分', color: '#2F9B83' }),
    ])
  })
})
