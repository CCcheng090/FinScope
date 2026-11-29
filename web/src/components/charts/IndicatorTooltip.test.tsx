import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { IndicatorTooltip } from './IndicatorTooltip'

describe('IndicatorTooltip', () => {
  it('uses the daily close time for a date-only cached candle', () => {
    render(<IndicatorTooltip left={0} top={0} timestamp="2026-01-30T00:00:00" mode="daily" rows={[]} />)

    expect(screen.getByText('2026-01-30 18:00')).toBeVisible()
  })

  it('preserves the actual intraday timestamp', () => {
    render(<IndicatorTooltip left={0} top={0} timestamp="2026-01-30T09:31:00" mode="intraday" rows={[]} />)

    expect(screen.getByText('2026-01-30 09:31')).toBeVisible()
  })
})
