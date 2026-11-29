/**
 * Lightweight Charts v5 accepts an ISO business-day string.  The API includes
 * an ISO timestamp, so preserve its separators instead of converting it to a
 * compact trading-date number.
 */
export function toChartDate(value: string): `${number}-${number}-${number}` {
  return value.slice(0, 10) as `${number}-${number}-${number}`
}

export function dailyChangePresentation(bars: Array<{ close: unknown }>) {
  const latest = bars.at(-1)?.close
  const previous = bars.at(-2)?.close
  if (typeof latest !== 'number' || !Number.isFinite(latest) || typeof previous !== 'number' || !Number.isFinite(previous) || previous === 0) {
    return { label: '涨跌幅未覆盖', tone: 'uncovered' as const }
  }

  const percent = ((latest - previous) / previous) * 100
  const prefix = percent > 0 ? '+' : ''
  return { label: `${prefix}${percent.toFixed(2)}%`, tone: percent > 0 ? 'up' as const : percent < 0 ? 'down' as const : 'flat' as const }
}

type LatestAverage = { close: number; ma5: number | null; ma20: number | null; ma60: number | null }
type MovingAverageName = 'MA5' | 'MA20' | 'MA60'

function formatPrice(value: number) {
  return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(value)
}

/** A deterministic, cached-data-only summary for the workbench. */
export function movingAverageInsights(latest: LatestAverage): string[] {
  const averages: Array<[MovingAverageName, number | null]> = [
    ['MA5', latest.ma5],
    ['MA20', latest.ma20],
    ['MA60', latest.ma60],
  ]
  const available = averages.filter((item): item is [MovingAverageName, number] => typeof item[1] === 'number')
  if (available.length === 0) return ['均线数据不足，当前仅展示已缓存的真实日线。']

  const above = available.filter(([, value]) => latest.close > value).map(([name]) => name)
  const below = available.filter(([, value]) => latest.close < value).map(([name]) => name)
  const priceRelation = [
    above.length ? `高于 ${above.join('、')}` : null,
    below.length ? `低于 ${below.join('、')}` : null,
  ].filter((item): item is string => item !== null).join('，')
  const order = [...available].sort((left, right) => right[1] - left[1]).map(([name]) => name).join(' > ')
  return [
    `最新收盘 ${formatPrice(latest.close)}，${priceRelation}。`,
    `均线排列：${order}；仅描述缓存指标，不构成交易建议。`,
  ]
}
