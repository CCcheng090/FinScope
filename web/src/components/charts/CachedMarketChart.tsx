import { useEffect, useRef } from 'react'
import { Alert } from 'antd'
import type { CachedBar } from '../../types/api'

interface CachedMarketChartProps {
  bars: CachedBar[]
}

function toBusinessDay(value: string) {
  return value.slice(0, 10).replaceAll('-', '') as `${number}${number}${number}${number}${number}${number}${number}${number}`
}

/**
 * Browser-only cached market chart. It deliberately receives only persisted
 * bars and does not synthesize price, moving-average, or volume series.
 */
export function CachedMarketChart({ bars }: CachedMarketChartProps) {
  const chartElement = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (bars.length === 0 || !chartElement.current || import.meta.env.MODE === 'test') return
    let disposed = false
    let removeResizeListener: (() => void) | undefined

    void import('lightweight-charts').then(({ CandlestickSeries, ColorType, HistogramSeries, LineSeries, createChart }) => {
      if (disposed || !chartElement.current) return
      const host = chartElement.current
      const chart = createChart(host, {
        autoSize: true,
        height: 340,
        layout: { background: { type: ColorType.Solid, color: '#ffffff' }, textColor: '#60708b' },
        grid: { vertLines: { color: '#f0f3f8' }, horzLines: { color: '#e8edf5' } },
        rightPriceScale: { borderColor: '#e0e7f0' },
        timeScale: { borderColor: '#e0e7f0', timeVisible: false },
      })
      const candle = chart.addSeries(CandlestickSeries, { upColor: '#1aa36f', downColor: '#df4b62', borderVisible: false, wickUpColor: '#1aa36f', wickDownColor: '#df4b62' })
      const volume = chart.addSeries(HistogramSeries, { priceFormat: { type: 'volume' }, priceScaleId: '' })
      volume.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } })
      const ma5 = chart.addSeries(LineSeries, { color: '#4f63f6', lineWidth: 2, title: 'MA5' })
      const ma20 = chart.addSeries(LineSeries, { color: '#d99016', lineWidth: 2, title: 'MA20' })
      const ma60 = chart.addSeries(LineSeries, { color: '#149968', lineWidth: 2, title: 'MA60' })
      candle.setData(bars.map((bar) => ({ time: toBusinessDay(bar.traded_at), open: bar.open, high: bar.high, low: bar.low, close: bar.close })))
      volume.setData(bars.map((bar) => ({ time: toBusinessDay(bar.traded_at), value: bar.volume, color: bar.close >= bar.open ? 'rgba(26,163,111,.35)' : 'rgba(223,75,98,.35)' })))
      ma5.setData(bars.flatMap((bar) => bar.ma5 === null ? [] : [{ time: toBusinessDay(bar.traded_at), value: bar.ma5 }]))
      ma20.setData(bars.flatMap((bar) => bar.ma20 === null ? [] : [{ time: toBusinessDay(bar.traded_at), value: bar.ma20 }]))
      ma60.setData(bars.flatMap((bar) => bar.ma60 === null ? [] : [{ time: toBusinessDay(bar.traded_at), value: bar.ma60 }]))
      chart.timeScale().fitContent()
      const resize = () => chart.applyOptions({ width: host.clientWidth })
      window.addEventListener('resize', resize)
      removeResizeListener = () => window.removeEventListener('resize', resize)
      return () => chart.remove()
    })

    return () => { disposed = true; removeResizeListener?.() }
  }, [bars])

  if (bars.length === 0) {
    return <Alert type="warning" showIcon title="日线缓存未覆盖" description="未保存可绘制的真实日线、均线或成交量；系统没有补充演示走势。" />
  }

  return <figure className="cached-market-chart" aria-label="缓存 K 线图">
    <div ref={chartElement} className="cached-market-chart__canvas" data-testid="lightweight-market-chart" />
    <figcaption>缓存 K 线、MA5、MA20、MA60 与成交量；仅展示后端已保存的日线数据。</figcaption>
  </figure>
}
