export interface TooltipRow { label: string; value: string; color?: string }

function displayTimestamp(timestamp: string, mode: 'daily' | 'intraday'): string {
  const compact = timestamp.replace('T', ' ').slice(0, 16)
  return mode === 'daily' && compact.endsWith(' 00:00') ? `${compact.slice(0, 10)} 18:00` : compact
}

export function IndicatorTooltip({ left, top, timestamp, rows, mode = 'daily' }: { left: number; top: number; timestamp: string; rows: TooltipRow[]; mode?: 'daily' | 'intraday' }) {
  return <div className="stock-kline-chart__tooltip stock-kline-chart__tooltip--structured" style={{ left, top }}>
    <strong>{displayTimestamp(timestamp, mode)}</strong>
    {rows.map((row) => <div key={row.label}><i style={{ background: row.color ?? '#7d8797' }} /><span>{row.label}</span><b>{row.value}</b></div>)}
  </div>
}
