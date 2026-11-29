import type { JsonRecord } from '../../types/api'

export function formatDate(value: string | null | undefined) {
  if (!value) return '数据时间未保存'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

export function asRecordValue(record: JsonRecord, key: string): unknown {
  return record[key]
}

export function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '数据缺失'
  if (typeof value === 'number') return Number.isInteger(value) ? value.toLocaleString('zh-CN') : value.toLocaleString('zh-CN', { maximumFractionDigits: 4 })
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'string') return value
  return '已保存的结构化数据'
}

export function displayValuationMultiple(value: unknown, options?: { summary?: boolean }): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || value === 0) {
    return options?.summary ? '当前暂无可靠数据' : '—'
  }
  if (value < 0) return '亏损，不适用'
  return value.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
}
