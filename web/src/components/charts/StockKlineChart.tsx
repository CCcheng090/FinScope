import { useEffect, useMemo, useRef, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Checkbox, Segmented, Space, Tag } from 'antd'
import type { Time } from 'lightweight-charts'

import { dataAdapter } from '../../app/dataBoundary'
import type { CachedBar } from '../../types/api'
import { IndicatorSettingsDrawer } from './IndicatorSettingsDrawer'
import { IndicatorTooltip, type TooltipRow } from './IndicatorTooltip'
import { normalizeIndicatorParameters, useChartPreferenceStore } from './chartPreferenceStore'
import { aggregateBars, aShareCandleTone, selectLatestCalendarYear, type ChartInterval } from './chartTransforms'
import { calculateBoll, calculateEma, calculateKdj, calculateMacd, calculateSma } from './technicalIndicators'
import { dailyChangePresentation, toChartDate } from './stockKlinePresentation'

const intervalOptions: Array<{ label: string; value: ChartInterval }> = [
  { label: '日K', value: 'day' },
  { label: '周K', value: 'week' },
  { label: '月K', value: 'month' },
  { label: '季K', value: 'quarter' },
]
const mainColors = ['#8cf8b0', '#7c8cff', '#f5b74f', '#ff7da8', '#66d9e8', '#c084fc', '#fb923c', '#94a3b8']
type ChartBar = { traded_at: string; open: number; high: number; low: number; close: number; volume: number; ma5?: number | null; ma20?: number | null; ma60?: number | null }
type TooltipState = { left: number; top: number; timestamp: string; rows: TooltipRow[] }
type MainIndicator = 'ma' | 'ema' | 'boll'

function number(value: number) { return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(value) }
function formatVolume(value: number) {
  if (value >= 1e8) return `${(value / 1e8).toFixed(2)}亿`
  if (value >= 1e4) return `${(value / 1e4).toFixed(2)}万`
  return number(value)
}
function latestValue(latest: CachedBar | undefined) { return latest ? number(latest.close) : '—' }

export function StockKlineChart({ tsCode }: { tsCode: string }) {
  const [interval, setInterval] = useState<ChartInterval>('day')
  const [mainIndicators, setMainIndicators] = useState<MainIndicator[]>(['ema'])
  const [paneIndicator, setPaneIndicator] = useState<'volume' | 'macd' | 'kdj'>('volume')
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [tooltip, setTooltip] = useState<TooltipState | null>(null)
  const hostRef = useRef<HTMLDivElement>(null)
  const storedPreferences = useChartPreferenceStore((state) => {
    const preferences = state.preferences
    return preferences && typeof preferences === 'object' ? preferences[tsCode] : undefined
  })
  const preferences = useMemo(() => normalizeIndicatorParameters(storedPreferences), [storedPreferences])
  const dailyQuery = useQuery({ queryKey: ['daily-bars', tsCode, 'all'], queryFn: ({ signal }) => dataAdapter.getDailyBars(tsCode, 'all', signal), staleTime: 30_000 })
  const dailyBars = useMemo(() => dailyQuery.data?.bars ?? [], [dailyQuery.data])
  const candleHistory = useMemo(() => aggregateBars(dailyBars, interval), [dailyBars, interval])
  const activeBars = useMemo(() => selectLatestCalendarYear(candleHistory), [candleHistory])
  const indicatorOffset = candleHistory.length - activeBars.length

  useEffect(() => {
    if (activeBars.length === 0 || !hostRef.current || import.meta.env.MODE === 'test') return
    let disposed = false
    let cleanup: (() => void) | undefined
    void import('lightweight-charts').then(({ CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, createChart }) => {
      if (disposed || !hostRef.current) return
      const host = hostRef.current
      const chart = createChart(host, {
        width: host.clientWidth,
        height: host.clientHeight,
        layout: { background: { type: ColorType.Solid, color: '#0b0f16' }, textColor: '#8d9bb0' },
        grid: {
          vertLines: { color: 'rgba(255, 255, 255, 0.04)' },
          horzLines: { color: 'rgba(255, 255, 255, 0.055)' },
        },
        crosshair: { mode: CrosshairMode.Normal },
        rightPriceScale: { borderColor: 'rgba(255, 255, 255, 0.085)' },
        timeScale: {
          borderColor: 'rgba(255, 255, 255, 0.085)',
          timeVisible: false,
          minBarSpacing: Math.max(4, host.clientWidth / (activeBars.length + 6)),
          fixLeftEdge: true,
          fixRightEdge: true,
          lockVisibleTimeRangeOnResize: true,
        },
        handleScroll: true,
        handleScale: true,
      })
      const time = (bar: ChartBar): Time => toChartDate(bar.traded_at)
      const maValues = preferences.ma.map((period) => calculateSma(candleHistory, period).slice(indicatorOffset))
      const emaValues = preferences.ema.map((period) => calculateEma(candleHistory, period).slice(indicatorOffset))
      const bollValues = calculateBoll(candleHistory, preferences.boll).slice(indicatorOffset)
      const macd = calculateMacd(activeBars, preferences.macd)
      const kdj = calculateKdj(activeBars, preferences.kdj)

      const candle = chart.addSeries(CandlestickSeries, {
        upColor: '#f25a62',
        downColor: '#2fc286',
        borderVisible: false,
        wickUpColor: '#f25a62',
        wickDownColor: '#2fc286',
      })
      const candleTones = activeBars.map((bar, index) => aShareCandleTone(bar, activeBars[index - 1]))
      const candleColor = (tone: 'up' | 'down' | 'flat') => (tone === 'up' ? '#f25a62' : tone === 'down' ? '#2fc286' : '#8a96a8')
      candle.setData(activeBars.map((bar, index) => {
        const color = candleColor(candleTones[index])
        return { time: time(bar), open: bar.open, high: bar.high, low: bar.low, close: bar.close, color, borderColor: color, wickColor: color }
      }))
      const addLines = (values: Array<number | null>, color: string) => {
        const series = chart.addSeries(LineSeries, { color, lineWidth: 1, lastValueVisible: false, priceLineVisible: false })
        series.setData(activeBars.flatMap((bar, index) => (values[index] === null || values[index] === undefined ? [] : [{ time: time(bar), value: values[index] as number }])))
      }
      if (mainIndicators.includes('ma')) maValues.forEach((values, index) => addLines(values, mainColors[index]))
      if (mainIndicators.includes('ema')) {
        emaValues.forEach((values, index) => {
          const period = preferences.ema[index]
          if (candleHistory.length < period) return
          addLines(values, mainColors[index])
        })
      }
      if (mainIndicators.includes('boll')) {
        addLines(bollValues.map((value) => value?.upper ?? null), '#7c8cff')
        addLines(bollValues.map((value) => value?.middle ?? null), '#f5b74f')
        addLines(bollValues.map((value) => value?.lower ?? null), '#7c8cff')
      }
      if (paneIndicator === 'volume') {
        const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: '' })
        volume.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } })
        volume.setData(activeBars.map((bar, index) => ({
          time: time(bar),
          value: bar.volume,
          color: candleTones[index] === 'up' ? 'rgba(242, 90, 98, 0.36)' : candleTones[index] === 'down' ? 'rgba(47, 194, 134, 0.36)' : 'rgba(148, 163, 184, 0.28)',
        })))
      }
      if (paneIndicator === 'macd' && macd.length) {
        const start = activeBars.length - macd.length
        const histogram = chart.addSeries(HistogramSeries, { priceScaleId: 'indicator', lastValueVisible: false, priceLineVisible: false })
        const dif = chart.addSeries(LineSeries, { color: '#7c8cff', lineWidth: 1, priceScaleId: 'indicator', lastValueVisible: false, priceLineVisible: false })
        const dea = chart.addSeries(LineSeries, { color: '#f5b74f', lineWidth: 1, priceScaleId: 'indicator', lastValueVisible: false, priceLineVisible: false })
        histogram.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } })
        histogram.setData(macd.map((item, index) => ({
          time: time(activeBars[start + index]),
          value: item.histogram,
          color: item.histogram >= 0 ? 'rgba(242, 90, 98, 0.44)' : 'rgba(47, 194, 134, 0.44)',
        })))
        dif.setData(macd.map((item, index) => ({ time: time(activeBars[start + index]), value: item.dif })))
        dea.setData(macd.map((item, index) => ({ time: time(activeBars[start + index]), value: item.dea })))
      }
      if (paneIndicator === 'kdj' && kdj.length) {
        const start = activeBars.length - kdj.length
        const kdjLines = [['#7c8cff', 'k'], ['#f5b74f', 'd'], ['#f25a62', 'j']] as const
        kdjLines.forEach(([color, key]) => {
          const series = chart.addSeries(LineSeries, { color, lineWidth: 1, priceScaleId: 'indicator', lastValueVisible: false, priceLineVisible: false })
          series.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } })
          series.setData(kdj.map((item, index) => ({ time: time(activeBars[start + index]), value: item[key] })))
        })
      }

      chart.subscribeCrosshairMove((event) => {
        if (!event.time || !event.point) { setTooltip(null); return }
        const label = typeof event.time === 'string' ? event.time : ''
        const index = activeBars.findIndex((bar) => bar.traded_at.slice(0, 10) === label)
        if (index < 0) { setTooltip(null); return }
        const bar = activeBars[index]
        const rows: TooltipRow[] = [
          { label: '开 / 高 / 低 / 收', value: `${number(bar.open)} / ${number(bar.high)} / ${number(bar.low)} / ${number(bar.close)}` },
          { label: '成交量', value: formatVolume(bar.volume), color: '#8d9bb0' },
        ]
        if (mainIndicators.includes('ema')) {
          preferences.ema.forEach((period, itemIndex) => {
            const value = emaValues[itemIndex][index]
            rows.push({ label: `EMA${period}`, value: candleHistory.length < period || value === undefined ? '历史不足' : number(value), color: mainColors[itemIndex] })
          })
        }
        if (mainIndicators.includes('boll')) {
          const value = bollValues[index]
          rows.push({ label: 'BOLL', value: value ? `${number(value.lower)} / ${number(value.middle)} / ${number(value.upper)}` : '历史不足', color: '#f5b74f' })
        }
        setTooltip({ left: Math.max(8, Math.min(event.point.x + 12, host.clientWidth - 220)), top: Math.max(8, Math.min(event.point.y + 12, 280)), timestamp: bar.traded_at, rows })
      })
      chart.timeScale().fitContent()
      const observer = new ResizeObserver(() => chart.applyOptions({ width: host.clientWidth, height: host.clientHeight }))
      observer.observe(host)
      cleanup = () => { observer.disconnect(); chart.remove() }
    })
    return () => { disposed = true; cleanup?.() }
  }, [activeBars, candleHistory, indicatorOffset, mainIndicators, paneIndicator, preferences])

  const latest = dailyBars.at(-1)
  const previous = dailyBars.at(-2)
  const previousClose = previous?.close ?? null
  const hasComparablePreviousClose = previousClose !== null && previousClose > 0
  const changeAmount = latest && previousClose !== null ? latest.close - previousClose : null
  const changePercent = changeAmount !== null && hasComparablePreviousClose ? (changeAmount / previousClose) * 100 : null
  const amplitude = latest && hasComparablePreviousClose ? ((latest.high - latest.low) / previousClose) * 100 : null
  const priorFiveVolumes = dailyBars.slice(-6, -1).map((bar) => bar.volume)
  const averageVolume5 = priorFiveVolumes.length === 5 ? priorFiveVolumes.reduce((total, volume) => total + volume, 0) / 5 : null
  const volumeRatio = latest && averageVolume5 !== null && averageVolume5 > 0 ? latest.volume / averageVolume5 : null
  const movementTone = changeAmount === null ? 'flat' : changeAmount > 0 ? 'up' : changeAmount < 0 ? 'down' : 'flat'
  const dailyChange = dailyChangePresentation(dailyBars)

  if (dailyQuery.isLoading) return <Alert type="info" showIcon title="正在读取本地日线缓存" />
  if (dailyQuery.isError || !dailyQuery.data || dailyBars.length === 0) return <Alert type="warning" showIcon title="日线缓存未覆盖" description="未保存可绘制的真实 OHLCV 数据。" />

  return (
    <section className="stock-kline-chart" aria-label="专业 K 线图">
      <div className="stock-kline-chart__ohlc" aria-label="最新日线行情">
        <div className="stock-kline-chart__latest-close">
          <span>最新收盘（含涨跌）</span>
          <div>
            <strong>{latestValue(latest)}</strong>
            <em className={`stock-kline-chart__daily-change stock-kline-chart__daily-change--${dailyChange.tone}`}>
              {dailyChange.label}
            </em>
          </div>
        </div>
        <div className="stock-kline-chart__market-facts">
          <span>昨收 <strong>{previousClose === null ? '—' : number(previousClose)}</strong></span>
          <span>开盘 <strong>{latest ? number(latest.open) : '—'}</strong></span>
          <span>最高 <strong>{latest ? number(latest.high) : '—'}</strong></span>
          <span>最低 <strong>{latest ? number(latest.low) : '—'}</strong></span>
          <span>收盘 <strong>{latest ? number(latest.close) : '—'}</strong></span>
          <span>涨跌额 <strong className={`stock-kline-chart__fact--${movementTone}`}>{changeAmount === null ? '—' : `${changeAmount > 0 ? '+' : ''}${number(changeAmount)}`}</strong></span>
          <span>涨跌幅 <strong className={`stock-kline-chart__fact--${movementTone}`}>{changePercent === null ? '—' : `${changePercent > 0 ? '+' : ''}${number(changePercent)}%`}</strong></span>
          <span>振幅 <strong>{amplitude === null ? '—' : `${number(amplitude)}%`}</strong></span>
          <span>成交量 <strong>{latest ? formatVolume(latest.volume) : '—'}</strong></span>
          <span>量比 <strong>{volumeRatio === null ? '—' : number(volumeRatio)}</strong></span>
        </div>
      </div>

      <div className="stock-kline-chart__toolbar">
        <Space size={10}>
          <Segmented<ChartInterval> aria-label="K线周期" value={interval} onChange={setInterval} options={intervalOptions} />
          <Checkbox.Group
            aria-label="主图指标"
            value={mainIndicators}
            onChange={(values) => setMainIndicators(values as MainIndicator[])}
            options={[{ label: 'MA', value: 'ma' }, { label: 'EMA', value: 'ema' }, { label: 'BOLL', value: 'boll' }]}
          />
          <Segmented<'volume' | 'macd' | 'kdj'>
            aria-label="副图指标"
            value={paneIndicator}
            onChange={setPaneIndicator}
            options={[{ label: '成交量', value: 'volume' }, { label: 'MACD', value: 'macd' }, { label: 'KDJ', value: 'kdj' }]}
          />
        </Space>
        <Space size={8}>
          <Tag className="numeric" style={{ margin: 0 }}>日线缓存 {dailyQuery.data.total_count} 根</Tag>
          <Button size="small" onClick={() => setSettingsOpen(true)}>指标设置</Button>
        </Space>
      </div>

      <div className="stock-kline-chart__host" ref={hostRef} data-testid="stock-kline-chart">
        {tooltip ? <IndicatorTooltip {...tooltip} mode="daily" /> : null}
      </div>
      <IndicatorSettingsDrawer tsCode={tsCode} open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </section>
  )
}
