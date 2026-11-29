export interface TechnicalBar {
  high: number
  low: number
  close: number
}

export interface MacdParameters { fast: number; slow: number; signal: number }
export interface KdjParameters { period: number; kSmooth: number; dSmooth: number }
export interface MacdValue { dif: number; dea: number; histogram: number }
export interface KdjValue { k: number; d: number; j: number }
export interface BollParameters { period: number; multiplier: number }
export interface BollValue { middle: number; upper: number; lower: number }

const round = (value: number) => Number(value.toFixed(2))

export function calculateEma(values: Array<{ close: number }>, period: number): number[] {
  if (!Number.isInteger(period) || period < 2 || values.length === 0) return []
  const alpha = 2 / (period + 1)
  let previous = values[0].close
  const result = [round(previous)]
  for (const value of values.slice(1)) {
    previous = value.close * alpha + previous * (1 - alpha)
    result.push(round(previous))
  }
  return result
}

export function calculateSma(values: Array<{ close: number }>, period: number): Array<number | null> {
  if (!Number.isInteger(period) || period < 2) return values.map(() => null)
  return values.map((_, index) => {
    if (index + 1 < period) return null
    const window = values.slice(index - period + 1, index + 1)
    return round(window.reduce((sum, item) => sum + item.close, 0) / period)
  })
}

export function calculateBoll(values: Array<{ close: number }>, parameters: BollParameters): Array<BollValue | null> {
  const { period, multiplier } = parameters
  if (!Number.isInteger(period) || period < 2 || !Number.isFinite(multiplier) || multiplier <= 0) return values.map(() => null)
  return values.map((_, index) => {
    if (index + 1 < period) return null
    const window = values.slice(index - period + 1, index + 1).map((item) => item.close)
    const middle = window.reduce((sum, value) => sum + value, 0) / period
    const variance = window.reduce((sum, value) => sum + (value - middle) ** 2, 0) / period
    const deviation = Math.sqrt(variance)
    return { middle: round(middle), upper: round(middle + multiplier * deviation), lower: round(middle - multiplier * deviation) }
  })
}

export function calculateMacd(bars: TechnicalBar[], parameters: MacdParameters): MacdValue[] {
  const { fast, slow, signal } = parameters
  if (!Number.isInteger(fast) || !Number.isInteger(slow) || !Number.isInteger(signal) || fast < 2 || slow <= fast || signal < 2 || bars.length < slow) return []
  const fastValues = calculateEma(bars, fast)
  const slowValues = calculateEma(bars, slow)
  const difValues = bars.map((_, index) => round(fastValues[index] - slowValues[index]))
  const deaValues = calculateEma(difValues.map((close) => ({ close })), signal)
  return bars.map((_, index) => ({
    dif: difValues[index],
    dea: deaValues[index],
    histogram: round(2 * (difValues[index] - deaValues[index])),
  }))
}

export function calculateKdj(bars: TechnicalBar[], parameters: KdjParameters): KdjValue[] {
  const { period, kSmooth, dSmooth } = parameters
  if (!Number.isInteger(period) || !Number.isInteger(kSmooth) || !Number.isInteger(dSmooth) || period < 2 || kSmooth < 1 || dSmooth < 1 || bars.length < period) return []
  const result: KdjValue[] = []
  let previousK = 50
  let previousD = 50
  for (let index = period - 1; index < bars.length; index += 1) {
    const window = bars.slice(index - period + 1, index + 1)
    const high = Math.max(...window.map((bar) => bar.high))
    const low = Math.min(...window.map((bar) => bar.low))
    const rsv = high === low ? 50 : ((bars[index].close - low) / (high - low)) * 100
    const k = (rsv + (kSmooth - 1) * previousK) / kSmooth
    const d = (k + (dSmooth - 1) * previousD) / dSmooth
    result.push({ k: round(k), d: round(d), j: round(3 * k - 2 * d) })
    previousK = k
    previousD = d
  }
  return result
}
