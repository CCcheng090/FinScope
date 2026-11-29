import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Checkbox, Segmented, Space, Tag, Typography, message } from 'antd'
import type { Time, UTCTimestamp } from 'lightweight-charts'

import { refreshIntradayBars } from '../../api/actions'
import { getIntradayBars } from '../../api/stocks'
import { dataAdapter } from '../../app/dataBoundary'
import type { CachedBar } from '../../types/api'
import { IndicatorSettingsDrawer } from './IndicatorSettingsDrawer'
import { IndicatorTooltip, type TooltipRow } from './IndicatorTooltip'
import { normalizeIndicatorParameters, useChartPreferenceStore } from './chartPreferenceStore'
import { aggregateBars, aShareCandleTone, aShareIntradayTickLabel, calculateVwap, isAshareContinuousTradingTime, previousCloseForSession, selectLatestCalendarYear, toAshareWallClockTimestamp, type ChartInterval } from './chartTransforms'
import { calculateBoll, calculateEma, calculateKdj, calculateMacd, calculateSma } from './technicalIndicators'
import { dailyChangePresentation, toChartDate } from './stockKlinePresentation'

const intervalOptions: Array<{ label: string; value: ChartInterval }> = [
  { label: '日K', value: 'day' }, { label: '周K', value: 'week' }, { label: '月K', value: 'month' }, { label: '季K', value: 'quarter' },
]
const mainColors = ['#526ce8', '#d99016', '#149968', '#d15f8f', '#7585a6', '#26a6a6', '#9c6ade', '#a66d2f']
type ChartBar = { traded_at: string; open: number; high: number; low: number; close: number; volume: number; ma5?: number | null; ma20?: number | null; ma60?: number | null }
type TooltipState = { left: number; top: number; timestamp: string; rows: TooltipRow[] }
type MainIndicator = 'ma' | 'ema' | 'boll'

function number(value: number) { return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 }).format(value) }
function latestValue(latest: CachedBar | undefined) { return latest ? number(latest.close) : '—' }
function chartTime(value: string, mode: 'candle' | 'intraday'): Time { return mode === 'intraday' ? toAshareWallClockTimestamp(value) as UTCTimestamp : toChartDate(value) }
function timeLabel(value: unknown, mode: 'candle' | 'intraday') { return mode === 'intraday' && typeof value === 'number' ? aShareIntradayTickLabel(value) : typeof value === 'string' ? value : '' }

export function StockKlineChart({ tsCode }: { tsCode: string }) {
  const [interval, setInterval] = useState<ChartInterval>('day')
  const [chartMode, setChartMode] = useState<'candle' | 'intraday'>('candle')
  const [mainIndicators, setMainIndicators] = useState<MainIndicator[]>(['ema'])
  const [paneIndicator, setPaneIndicator] = useState<'volume' | 'macd' | 'kdj'>('volume')
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [tooltip, setTooltip] = useState<TooltipState | null>(null)
  const hostRef = useRef<HTMLDivElement>(null)
  const queryClient = useQueryClient()
  const storedPreferences = useChartPreferenceStore((state) => {
    const preferences = state.preferences
    return preferences && typeof preferences === 'object' ? preferences[tsCode] : undefined
  })
  const preferences = useMemo(() => normalizeIndicatorParameters(storedPreferences), [storedPreferences])
  const dailyQuery = useQuery({ queryKey: ['daily-bars', tsCode, 'all'], queryFn: ({ signal }) => dataAdapter.getDailyBars(tsCode, 'all', signal), staleTime: 30_000 })
  const intradayQuery = useQuery({ queryKey: ['intraday-bars', tsCode, '1'], queryFn: ({ signal }) => getIntradayBars(tsCode, '1', undefined, signal), enabled: chartMode === 'intraday', staleTime: 30_000 })
  const [messageApi, messageContext] = message.useMessage()
  const refresh = useMutation({
    mutationFn: () => refreshIntradayBars(tsCode, '1'),
    onSuccess: async (outcome) => {
      if (outcome.status === 'succeeded') { messageApi.success('一分钟分时数据已刷新并保存到本地缓存。'); await queryClient.invalidateQueries({ queryKey: ['intraday-bars', tsCode, '1'] }) }
      else messageApi.warning('分时数据刷新未完成；已保留原有本地缓存。')
    },
    onError: () => messageApi.error('分时数据刷新失败；原有本地缓存未被替换。'),
  })
  const dailyBars = useMemo(() => dailyQuery.data?.bars ?? [], [dailyQuery.data])
  const candleHistory = useMemo(() => aggregateBars(dailyBars, interval), [dailyBars, interval])
  const candleBars = useMemo(() => selectLatestCalendarYear(candleHistory), [candleHistory])
  const intradayBars = useMemo(() => (intradayQuery.data?.bars ?? []).filter((bar) => isAshareContinuousTradingTime(bar.traded_at)), [intradayQuery.data])
  const activeBars = chartMode === 'candle' ? candleBars : intradayBars
  const indicatorBars = chartMode === 'candle' ? candleHistory : intradayBars
  const indicatorOffset = chartMode === 'candle' ? candleHistory.length - candleBars.length : 0
  const priorClose = useMemo(() => intradayQuery.data ? previousCloseForSession(dailyBars, intradayQuery.data.session_date) : null, [dailyBars, intradayQuery.data])

  useEffect(() => {
    if (activeBars.length === 0 || !hostRef.current || import.meta.env.MODE === 'test') return
    let disposed = false
    let cleanup: (() => void) | undefined
    void import('lightweight-charts').then(({ CandlestickSeries, ColorType, CrosshairMode, HistogramSeries, LineSeries, LineStyle, createChart }) => {
      if (disposed || !hostRef.current) return
      const host = hostRef.current
      const chart = createChart(host, {
        width: host.clientWidth, height: host.clientHeight,
        layout: { background: { type: ColorType.Solid, color: '#ffffff' }, textColor: '#60708b' },
        grid: { vertLines: { color: '#f0f3f8' }, horzLines: { color: '#e8edf5' } }, crosshair: { mode: CrosshairMode.Normal }, rightPriceScale: { borderColor: '#e0e7f0' },
        timeScale: { borderColor: '#e0e7f0', timeVisible: chartMode === 'intraday', minBarSpacing: Math.max(4, host.clientWidth / (activeBars.length + 6)), fixLeftEdge: true, fixRightEdge: true, lockVisibleTimeRangeOnResize: true, tickMarkFormatter: chartMode === 'intraday' ? (time: Time) => typeof time === 'number' ? aShareIntradayTickLabel(time) : '' : undefined }, handleScroll: true, handleScale: true,
      })
      const time = (bar: ChartBar) => chartTime(bar.traded_at, chartMode)
      const maValues = preferences.ma.map((period) => calculateSma(indicatorBars, period).slice(indicatorOffset))
      const emaValues = preferences.ema.map((period) => calculateEma(indicatorBars, period).slice(indicatorOffset))
      const bollValues = calculateBoll(indicatorBars, preferences.boll).slice(indicatorOffset)
      const macd = calculateMacd(activeBars, preferences.macd)
      const kdj = calculateKdj(activeBars, preferences.kdj)
      if (chartMode === 'intraday') {
        const price = chart.addSeries(LineSeries, { color: '#182033', lineWidth: 2, lastValueVisible: false, priceLineVisible: false })
        const vwap = chart.addSeries(LineSeries, { color: '#d99016', lineWidth: 1, lastValueVisible: false, priceLineVisible: false })
        price.setData(activeBars.map((bar) => ({ time: time(bar), value: bar.close })))
        vwap.setData(calculateVwap(activeBars).map((value, index) => ({ time: time(activeBars[index]), value })))
        if (priorClose !== null) price.createPriceLine({ price: priorClose, color: '#aeb7c7', lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: false, title: '' })
      } else {
        const candle = chart.addSeries(CandlestickSeries, { upColor: '#df4b62', downColor: '#1b9b6b', borderVisible: false, wickUpColor: '#df4b62', wickDownColor: '#1b9b6b' })
        const candleTones = activeBars.map((bar, index) => aShareCandleTone(bar, activeBars[index - 1]))
        const candleColor = (tone: 'up' | 'down' | 'flat') => tone === 'up' ? '#df4b62' : tone === 'down' ? '#1b9b6b' : '#8a96a8'
        candle.setData(activeBars.map((bar, index) => {
          const color = candleColor(candleTones[index])
          return { time: time(bar), open: bar.open, high: bar.high, low: bar.low, close: bar.close, color, borderColor: color, wickColor: color }
        }))
        const addLines = (values: Array<number | null>, color: string) => {
          const series = chart.addSeries(LineSeries, { color, lineWidth: 1, lastValueVisible: false, priceLineVisible: false })
          series.setData(activeBars.flatMap((bar, index) => values[index] === null || values[index] === undefined ? [] : [{ time: time(bar), value: values[index] as number }]))
        }
        if (mainIndicators.includes('ma')) maValues.forEach((values, index) => addLines(values, mainColors[index]))
        if (mainIndicators.includes('ema')) emaValues.forEach((values, index) => {
          const period = preferences.ema[index]
          if (indicatorBars.length < period) return
          addLines(values, mainColors[index])
        })
        if (mainIndicators.includes('boll')) {
          addLines(bollValues.map((value) => value?.upper ?? null), '#8799b8')
          addLines(bollValues.map((value) => value?.middle ?? null), '#d99016')
          addLines(bollValues.map((value) => value?.lower ?? null), '#8799b8')
        }
        if (paneIndicator === 'volume') {
          const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: '' })
          volume.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } })
          volume.setData(activeBars.map((bar, index) => ({ time: time(bar), value: bar.volume, color: candleTones[index] === 'up' ? 'rgba(223,75,98,.36)' : candleTones[index] === 'down' ? 'rgba(27,155,107,.36)' : 'rgba(138,150,168,.32)' })))
        }
        if (paneIndicator === 'macd' && macd.length) {
          const start = activeBars.length - macd.length
          const histogram = chart.addSeries(HistogramSeries, { priceScaleId: 'indicator', lastValueVisible: false, priceLineVisible: false })
          const dif = chart.addSeries(LineSeries, { color: '#526ce8', lineWidth: 1, priceScaleId: 'indicator', lastValueVisible: false, priceLineVisible: false })
          const dea = chart.addSeries(LineSeries, { color: '#d99016', lineWidth: 1, priceScaleId: 'indicator', lastValueVisible: false, priceLineVisible: false })
          histogram.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } })
          histogram.setData(macd.map((item, index) => ({ time: time(activeBars[start + index]), value: item.histogram, color: item.histogram >= 0 ? 'rgba(223,75,98,.42)' : 'rgba(27,155,107,.42)' })))
          dif.setData(macd.map((item, index) => ({ time: time(activeBars[start + index]), value: item.dif }))); dea.setData(macd.map((item, index) => ({ time: time(activeBars[start + index]), value: item.dea })))
        }
        if (paneIndicator === 'kdj' && kdj.length) {
          const start = activeBars.length - kdj.length
          const kdjLines = [['#526ce8', 'k'], ['#d99016', 'd'], ['#df4b62', 'j']] as const
          kdjLines.forEach(([color, key]) => { const series = chart.addSeries(LineSeries, { color, lineWidth: 1, priceScaleId: 'indicator', lastValueVisible: false, priceLineVisible: false }); series.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } }); series.setData(kdj.map((item, index) => ({ time: time(activeBars[start + index]), value: item[key] }))) })
        }
      }
      chart.subscribeCrosshairMove((event) => {
        if (!event.time || !event.point) { setTooltip(null); return }
        const label = timeLabel(event.time, chartMode)
        const index = chartMode === 'intraday' ? activeBars.findIndex((bar) => toAshareWallClockTimestamp(bar.traded_at) === event.time) : activeBars.findIndex((bar) => bar.traded_at.slice(0, 10) === label)
        if (index < 0) { setTooltip(null); return }
        const bar = activeBars[index]
        const rows: TooltipRow[] = chartMode === 'intraday'
          ? [{ label: '价格', value: number(bar.close), color: '#182033' }, { label: '成交量', value: number(bar.volume), color: '#7d8797' }, { label: 'VWAP', value: number(calculateVwap(activeBars)[index]), color: '#d99016' }, { label: '前收', value: priorClose === null ? '未覆盖' : number(priorClose), color: '#aeb7c7' }]
          : [{ label: '开 / 高 / 低 / 收', value: `${number(bar.open)} / ${number(bar.high)} / ${number(bar.low)} / ${number(bar.close)}` }, { label: '成交量', value: number(bar.volume), color: '#7d8797' }]
        if (chartMode === 'candle' && mainIndicators.includes('ema')) preferences.ema.forEach((period, itemIndex) => {
          const value = emaValues[itemIndex][index]
          rows.push({ label: `EMA${period}`, value: indicatorBars.length < period || value === undefined ? '历史不足' : number(value), color: mainColors[itemIndex] })
        })
        if (chartMode === 'candle' && mainIndicators.includes('boll')) { const value = bollValues[index]; rows.push({ label: 'BOLL', value: value ? `${number(value.lower)} / ${number(value.middle)} / ${number(value.upper)}` : '历史不足', color: '#d99016' }) }
        setTooltip({ left: Math.max(8, Math.min(event.point.x + 12, host.clientWidth - 220)), top: Math.max(8, Math.min(event.point.y + 12, 280)), timestamp: bar.traded_at, rows })
      })
      chart.timeScale().fitContent()
      const observer = new ResizeObserver(() => chart.applyOptions({ width: host.clientWidth, height: host.clientHeight })); observer.observe(host)
      cleanup = () => { observer.disconnect(); chart.remove() }
    })
    return () => { disposed = true; cleanup?.() }
  }, [activeBars, chartMode, indicatorBars, indicatorOffset, mainIndicators, paneIndicator, preferences, priorClose])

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
  if (dailyQuery.isLoading) return <Alert type="info" showIcon title="正在读取本地日线缓存" description="该请求只读取 FastAPI 的 SQLite 日线接口，不访问行情 Provider。" />
  if (dailyQuery.isError || !dailyQuery.data || dailyBars.length === 0) return <Alert type="warning" showIcon title="日线缓存未覆盖" description="未保存可绘制的真实 OHLCV 数据；系统没有补充演示走势。" />
  const intradayUnavailable = chartMode === 'intraday' && (!intradayQuery.data || intradayBars.length === 0)
  return <section className="stock-kline-chart" aria-label="专业 K 线图">
    {messageContext}
    <div className="stock-kline-chart__ohlc" aria-label="最新日线行情">
      <div className="stock-kline-chart__latest-close"><span>最新收盘（含涨跌）</span><div><strong>{latestValue(latest)}</strong><em className={`stock-kline-chart__daily-change stock-kline-chart__daily-change--${dailyChange.tone}`}>{dailyChange.label}</em></div></div>
      <div className="stock-kline-chart__market-facts">
        <span>昨收 <strong>{previousClose === null ? '—' : number(previousClose)}</strong></span>
        <span>开盘 <strong>{latest ? number(latest.open) : '—'}</strong></span>
        <span>最高 <strong>{latest ? number(latest.high) : '—'}</strong></span>
        <span>最低 <strong>{latest ? number(latest.low) : '—'}</strong></span>
        <span>收盘 <strong>{latest ? number(latest.close) : '—'}</strong></span>
        <span>涨跌额 <strong className={`stock-kline-chart__fact--${movementTone}`}>{changeAmount === null ? '—' : `${changeAmount > 0 ? '+' : ''}${number(changeAmount)}`}</strong></span>
        <span>涨跌幅 <strong className={`stock-kline-chart__fact--${movementTone}`}>{changePercent === null ? '—' : `${changePercent > 0 ? '+' : ''}${number(changePercent)}%`}</strong></span>
        <span>振幅 <strong>{amplitude === null ? '—' : `${number(amplitude)}%`}</strong></span>
        <span>成交量 <strong>{latest ? number(latest.volume) : '—'}</strong></span>
        <span>量比 <strong>{volumeRatio === null ? '—' : number(volumeRatio)}</strong></span>
      </div>
    </div>
    <div className="stock-kline-chart__toolbar"><Space wrap><Segmented<'candle' | 'intraday'> aria-label="图表类型" value={chartMode} onChange={setChartMode} options={[{ label: 'K 线', value: 'candle' }, { label: '分时', value: 'intraday' }]} />{chartMode === 'candle' ? <><Segmented<ChartInterval> aria-label="K线周期" value={interval} onChange={setInterval} options={intervalOptions} /><Checkbox.Group aria-label="主图指标" value={mainIndicators} onChange={(values) => setMainIndicators(values as MainIndicator[])} options={[{ label: 'MA', value: 'ma' }, { label: 'EMA', value: 'ema' }, { label: 'BOLL', value: 'boll' }]} /><Segmented<'volume' | 'macd' | 'kdj'> aria-label="副图指标" value={paneIndicator} onChange={setPaneIndicator} options={[{ label: '成交量', value: 'volume' }, { label: 'MACD', value: 'macd' }, { label: 'KDJ', value: 'kdj' }]} /><Button onClick={() => setSettingsOpen(true)}>指标设置</Button></> : <Button onClick={() => refresh.mutate()} loading={refresh.isPending}>刷新分时数据</Button>}<Tag color="blue">日线缓存 {dailyQuery.data.total_count} 根</Tag></Space><Typography.Text type="secondary">默认展示近一年；指标按完整日线缓存计算</Typography.Text></div>
    {intradayUnavailable ? <Alert type="warning" showIcon title={intradayQuery.isLoading ? '正在读取分时本地缓存' : intradayQuery.data?.state === '来源不可用' ? '分时来源暂不可用' : '分时数据未覆盖'} description="分时页面不会自动访问 Provider；请点击“刷新分时数据”后再查看已验证的本地缓存。" /> : <div className="stock-kline-chart__host" ref={hostRef} data-testid="stock-kline-chart">{tooltip ? <IndicatorTooltip {...tooltip} mode={chartMode === 'candle' ? 'daily' : 'intraday'} /> : null}</div>}
    {chartMode === 'candle' ? <IndicatorSettingsDrawer tsCode={tsCode} open={settingsOpen} onClose={() => setSettingsOpen(false)} /> : null}
  </section>
}
