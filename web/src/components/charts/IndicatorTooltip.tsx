import { useLayoutEffect, useRef, useState } from 'react'

export interface TooltipRow {
  label: string
  value: string
  color?: string
  wide?: boolean
}

export interface TooltipOhlc {
  open: string
  high: string
  low: string
  close: string
  changePct?: string
  tone?: 'up' | 'down' | 'flat'
}

function displayTimestamp(timestamp: string, mode: 'daily' | 'intraday'): string {
  const compact = timestamp.replace('T', ' ').slice(0, 16)
  return mode === 'daily' && compact.endsWith(' 00:00') ? `${compact.slice(0, 10)} 18:00` : compact
}

export function IndicatorTooltip({
  left,
  top,
  timestamp,
  rows,
  ohlc,
  mode = 'daily',
}: {
  left: number
  top: number
  timestamp: string
  rows: TooltipRow[]
  ohlc?: TooltipOhlc
  mode?: 'daily' | 'intraday'
}) {
  const ref = useRef<HTMLDivElement>(null)
  const [position, setPosition] = useState({ left, top })

  useLayoutEffect(() => {
    const el = ref.current
    const parent = el?.parentElement
    if (!el || !parent) {
      setPosition({ left, top })
      return
    }
    const parentWidth = parent.clientWidth
    const parentHeight = parent.clientHeight
    const width = el.offsetWidth
    const height = el.offsetHeight
    if (parentWidth <= 0 || parentHeight <= 0 || width <= 0 || height <= 0) {
      setPosition({ left, top })
      return
    }
    const pad = 8
    const gap = 14
    const nextLeft = left + gap + width <= parentWidth - pad
      ? left + gap
      : Math.max(pad, left - width - gap)
    const clampedLeft = Math.max(pad, Math.min(nextLeft, Math.max(pad, parentWidth - width - pad)))
    const preferredTop = top - height / 2
    const clampedTop = Math.max(pad, Math.min(preferredTop, Math.max(pad, parentHeight - height - pad)))
    setPosition({ left: clampedLeft, top: clampedTop })
  }, [left, top, rows, ohlc, timestamp])

  const wideRows = rows.filter((row) => row.wide)
  const compactRows = rows.filter((row) => !row.wide)
  const useTwoColumns = compactRows.length >= 4

  return (
    <div
      ref={ref}
      className="stock-kline-chart__tooltip stock-kline-chart__tooltip--structured"
      style={{ left: position.left, top: position.top }}
    >
      <div className="stock-kline-tooltip__head">
        <strong>{displayTimestamp(timestamp, mode)}</strong>
        {ohlc?.changePct ? (
          <span className={`stock-kline-tooltip__chg stock-kline-tooltip__chg--${ohlc.tone ?? 'flat'}`}>
            {ohlc.changePct}
          </span>
        ) : null}
      </div>

      {ohlc ? (
        <div className="stock-kline-tooltip__ohlc" aria-label="当根K线价格">
          <div><span>开</span><b>{ohlc.open}</b></div>
          <div><span>高</span><b>{ohlc.high}</b></div>
          <div><span>低</span><b>{ohlc.low}</b></div>
          <div><span>收</span><b className={`stock-kline-tooltip__close--${ohlc.tone ?? 'flat'}`}>{ohlc.close}</b></div>
        </div>
      ) : null}

      {wideRows.length > 0 ? (
        <div className="stock-kline-tooltip__rows">
          {wideRows.map((row) => (
            <div className="stock-kline-tooltip__row" key={row.label}>
              <i style={{ background: row.color ?? '#7d8797' }} />
              <span>{row.label}</span>
              <b>{row.value}</b>
            </div>
          ))}
        </div>
      ) : null}

      {compactRows.length > 0 ? (
        <div className={`stock-kline-tooltip__rows ${useTwoColumns ? 'stock-kline-tooltip__rows--grid' : ''}`}>
          {compactRows.map((row) => (
            <div className="stock-kline-tooltip__row" key={row.label}>
              <i style={{ background: row.color ?? '#7d8797' }} />
              <span>{row.label}</span>
              <b>{row.value}</b>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  )
}

