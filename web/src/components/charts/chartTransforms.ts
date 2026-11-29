export type ChartInterval = 'day' | 'week' | 'month' | 'quarter'

export interface OhlcvBar {
  traded_at: string
  open: number
  high: number
  low: number
  close: number
  volume: number
}

export type AShareCandleTone = 'up' | 'down' | 'flat'

export function aShareCandleTone(
  current: Pick<OhlcvBar, 'open' | 'high' | 'low' | 'close'>,
  previous?: Pick<OhlcvBar, 'close'>,
): AShareCandleTone {
  const isOnePriceBar = current.open === current.high && current.high === current.low && current.low === current.close
  if (isOnePriceBar && previous) {
    if (current.close > previous.close) return 'up'
    if (current.close < previous.close) return 'down'
  }
  if (current.close > current.open) return 'up'
  if (current.close < current.open) return 'down'
  return 'flat'
}

const round = (value: number) => Number(value.toFixed(2))

function intradayParts(value: string): [number, number, number, number, number, number] | null {
  const match = value.match(/^(\d{4})-(\d{2})-(\d{2})[T\s](\d{2}):(\d{2})(?::(\d{2}))?/) 
  if (!match) return null
  return [Number(match[1]), Number(match[2]), Number(match[3]), Number(match[4]), Number(match[5]), Number(match[6] ?? 0)]
}

/**
 * The cache stores exchange-local, timezone-naive timestamps.  Lightweight
 * Charts displays UTCTimestamps as UTC, so map the wall-clock fields directly
 * instead of letting the browser shift them by the viewer's timezone.
 */
export function toAshareWallClockTimestamp(value: string): number {
  const parts = intradayParts(value)
  if (!parts) return Number.NaN
  const [year, month, day, hour, minute, second] = parts
  return Date.UTC(year, month - 1, day, hour, minute, second) / 1000
}

export function isAshareContinuousTradingTime(value: string): boolean {
  const parts = intradayParts(value)
  if (!parts) return false
  const minutes = parts[3] * 60 + parts[4]
  return (minutes >= 9 * 60 + 30 && minutes <= 11 * 60 + 30) || (minutes >= 13 * 60 && minutes <= 15 * 60)
}

export function aShareIntradayTickLabel(timestamp: number): string {
  if (!Number.isFinite(timestamp)) return ''
  const date = new Date(timestamp * 1000)
  const hours = date.getUTCHours()
  const minutes = date.getUTCMinutes()
  const inSession = (hours === 9 && minutes >= 30) || (hours >= 10 && hours < 11) || (hours === 11 && minutes <= 30) || (hours === 13) || (hours === 14) || (hours === 15 && minutes === 0)
  return inSession ? `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}` : ''
}

function periodKey(value: string, interval: ChartInterval): string {
  const [year, month, day] = value.slice(0, 10).split('-').map(Number)
  const date = new Date(Date.UTC(year, month - 1, day))
  if (interval === 'day') return value.slice(0, 10)
  if (interval === 'month') return `${date.getUTCFullYear()}-${date.getUTCMonth() + 1}`
  if (interval === 'quarter') return `${date.getUTCFullYear()}-Q${Math.floor(date.getUTCMonth() / 3) + 1}`
  const weekday = date.getUTCDay() || 7
  date.setUTCDate(date.getUTCDate() + 4 - weekday)
  const yearStart = Date.UTC(date.getUTCFullYear(), 0, 1)
  return `${date.getUTCFullYear()}-W${Math.ceil(((date.getTime() - yearStart) / 86_400_000 + 1) / 7)}`
}

export function aggregateBars<T extends OhlcvBar>(bars: T[], interval: ChartInterval): OhlcvBar[] {
  const grouped = new Map<string, T[]>()
  bars.forEach((bar) => {
    const key = periodKey(bar.traded_at, interval)
    grouped.set(key, [...(grouped.get(key) ?? []), bar])
  })
  return [...grouped.values()].map((group) => ({
    traded_at: group.at(-1)!.traded_at,
    open: group[0].open,
    high: Math.max(...group.map((bar) => bar.high)),
    low: Math.min(...group.map((bar) => bar.low)),
    close: group.at(-1)!.close,
    volume: group.reduce((total, bar) => total + bar.volume, 0),
  }))
}

/** Keep the chart focused on the most recent year while callers retain all bars for indicators. */
export function selectLatestCalendarYear<T extends Pick<OhlcvBar, 'traded_at'>>(bars: T[]): T[] {
  const latest = bars.at(-1)
  if (!latest) return []
  const [year, month, day] = latest.traded_at.slice(0, 10).split('-').map(Number)
  const cutoff = new Date(Date.UTC(year - 1, month - 1, day)).toISOString().slice(0, 10)
  return bars.filter((bar) => bar.traded_at.slice(0, 10) >= cutoff)
}

export function calculateVwap<T extends OhlcvBar>(bars: T[]): number[] {
  let accumulatedTurnover = 0
  let accumulatedVolume = 0
  return bars.map((bar) => {
    accumulatedTurnover += ((bar.high + bar.low + bar.close) / 3) * bar.volume
    accumulatedVolume += bar.volume
    return accumulatedVolume > 0 ? round(accumulatedTurnover / accumulatedVolume) : 0
  })
}

export function previousCloseForSession<T extends Pick<OhlcvBar, 'traded_at' | 'close'>>(bars: T[], sessionDate: string): number | null {
  return bars.filter((bar) => bar.traded_at.slice(0, 10) < sessionDate).at(-1)?.close ?? null
}
