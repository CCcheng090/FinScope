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

  it('renders a compact OHLC grid and two-column indicator grid when dense', () => {
    const { container } = render(
      <IndicatorTooltip
        left={120}
        top={120}
        timestamp="2026-11-10T00:00:00"
        mode="daily"
        ohlc={{ open: '12.92', high: '13.71', low: '12.88', close: '13.2', changePct: '+2.15%', tone: 'up' }}
        rows={[
          { label: '成交量', value: '125.68万', wide: true },
          { label: 'EMA8', value: '12.71', color: '#8cf8b0' },
          { label: 'EMA13', value: '12.42', color: '#7c8cff' },
          { label: 'EMA21', value: '12.04', color: '#f5b74f' },
          { label: 'EMA55', value: '11.46', color: '#ff7da8' },
        ]}
      />,
    )

    expect(screen.getByLabelText('当根K线价格')).toBeVisible()
    expect(screen.getByText('+2.15%')).toBeVisible()
    expect(screen.getByText('125.68万')).toBeVisible()
    expect(container.querySelector('.stock-kline-tooltip__rows--grid')).not.toBeNull()
  })
})
