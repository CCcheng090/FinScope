import { beforeEach, describe, expect, it } from 'vitest'
import { resetChartPreferencesFromUrl } from './resetChartPreferences'

describe('resetChartPreferencesFromUrl', () => {
  beforeEach(() => {
    localStorage.clear()
    window.history.replaceState({}, '', '/watchlist/002156.SZ')
  })

  it('仅在一次性重置参数存在时删除图表偏好并移除参数', () => {
    localStorage.setItem('finscope-chart-preferences', '{"preferences":{}}')
    localStorage.setItem('unrelated-key', 'preserved')
    window.history.replaceState({}, '', '/watchlist/002156.SZ?resetChartPreferences=1')

    expect(resetChartPreferencesFromUrl()).toBe(true)
    expect(localStorage.getItem('finscope-chart-preferences')).toBeNull()
    expect(localStorage.getItem('unrelated-key')).toBe('preserved')
    expect(window.location.search).toBe('')
  })

  it('没有重置参数时不修改任何本地状态', () => {
    localStorage.setItem('finscope-chart-preferences', '{"preferences":{}}')

    expect(resetChartPreferencesFromUrl()).toBe(false)
    expect(localStorage.getItem('finscope-chart-preferences')).toBe('{"preferences":{}}')
  })
})
