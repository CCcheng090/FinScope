import { describe, expect, it } from 'vitest'

import { sourceAvailabilityPresentation } from './sourceStatus'

describe('sourceAvailabilityPresentation', () => {
  it.each([
    ['available', 'positive'], ['unavailable', 'uncovered'], ['permission_denied', 'uncovered'],
    ['stale', 'watch'], ['not_covered', 'uncovered'], ['invalid', 'uncovered'], ['empty', 'uncovered'],
    ['partial', 'watch'],
  ] as const)('preserves the backend availability value %s with its semantic tone', (availability, tone) => {
    expect(sourceAvailabilityPresentation(availability)).toMatchObject({ value: availability, tone })
  })

  it('uses a truthful Chinese label when only part of a card is covered', () => {
    expect(sourceAvailabilityPresentation('partial')).toMatchObject({ label: '部分可用', tone: 'watch' })
  })
})
