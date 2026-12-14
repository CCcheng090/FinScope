import { useEffect, useMemo, useRef } from 'react'
import { Alert } from 'antd'

interface RadarPoint {
  key: string
  name: string
  value: number | null
  state: string
  summary: string
  source_ids: string[]
}

interface OptionalRadarChartProps {
  data: unknown
}

function readRadarPoints(value: unknown): RadarPoint[] {
  const items = value && typeof value === 'object' && Array.isArray((value as Record<string, unknown>).items)
    ? (value as Record<string, unknown>).items as unknown[]
    : []
  return items.flatMap((item) => {
    if (!item || typeof item !== 'object') return []
    const record = item as Record<string, unknown>
    const numeric = typeof record.value === 'number' && Number.isFinite(record.value) ? record.value : null
    return typeof record.key === 'string' && typeof record.name === 'string' && typeof record.state === 'string' && typeof record.summary === 'string'
      ? [{
          key: record.key,
          name: record.name,
          value: numeric,
          state: record.state,
          summary: record.summary,
          source_ids: Array.isArray(record.source_ids) ? record.source_ids.filter((source): source is string => typeof source === 'string') : [],
        }]
      : []
  })
}

/** The radar appears only for an explicitly supplied backend metric payload. */
export function OptionalRadarChart({ data }: OptionalRadarChartProps) {
  const element = useRef<HTMLDivElement>(null)
  const points = useMemo(() => readRadarPoints(data), [data])
  const complete = points.length === 5 && points.every((point) => point.state === 'available' && point.value !== null)
  const uncovered = points.filter((point) => point.state !== 'available' || point.value === null)

  useEffect(() => {
    if (!complete || !element.current || import.meta.env.MODE === 'test') return
    let chart: import('echarts').ECharts | undefined
    void import('echarts').then((echarts) => {
      if (!element.current) return
      chart = echarts.init(element.current)
      chart.setOption({
        tooltip: {
          trigger: 'item',
          backgroundColor: 'rgba(14, 18, 26, 0.94)',
          borderColor: 'rgba(255, 255, 255, 0.14)',
          textStyle: { color: '#f4f7fa' },
          valueFormatter: (value: number | string) => `${value} 风险值`,
        },
        radar: {
          indicator: points.map((point) => ({ name: point.name, max: 100 })),
          axisName: { color: 'rgba(244, 247, 250, 0.72)', fontSize: 12 },
          splitArea: { areaStyle: { color: ['rgba(255, 255, 255, 0.03)', 'rgba(255, 255, 255, 0.015)'] } },
          splitLine: { lineStyle: { color: 'rgba(255, 255, 255, 0.08)' } },
          axisLine: { lineStyle: { color: 'rgba(255, 255, 255, 0.10)' } },
        },
        series: [{
          type: 'radar',
          data: [{
            value: points.map((point) => point.value!),
            areaStyle: { color: 'rgba(140, 248, 176, 0.16)' },
            lineStyle: { color: '#8cf8b0', width: 2 },
            itemStyle: { color: '#8cf8b0' },
          }],
        }],
      })
    })
    return () => chart?.dispose()
  }, [complete, points])

  if (points.length === 0) return <Alert type="info" showIcon title="风险雷达未覆盖" description="后端尚未返回可审计的风险雷达指标；不会以估算或演示数据补图。" />
  if (!complete) return <Alert type="info" showIcon title="风险雷达部分未覆盖" description={<div>以下维度暂不绘制为低风险：{uncovered.map((point) => <div key={point.key}>{point.name}：{point.summary}</div>)}</div>} />
  return <><div ref={element} className="optional-radar-chart" aria-label="后端五维风险雷达" /><div className="workbench-source-status-list">{points.map((point) => <div key={point.key}><strong>{point.name}：{point.value}</strong><span>{point.summary}</span></div>)}</div></>
}
