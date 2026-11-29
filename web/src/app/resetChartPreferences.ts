const chartPreferenceStorageKey = 'finscope-chart-preferences'
const resetParameter = 'resetChartPreferences'

/**
 * 仅供受控维护链接使用：清除当前站点的图表偏好，不触及其他本地缓存。
 */
export function resetChartPreferencesFromUrl(): boolean {
  const url = new URL(window.location.href)
  if (url.searchParams.get(resetParameter) !== '1') return false

  localStorage.removeItem(chartPreferenceStorageKey)
  url.searchParams.delete(resetParameter)
  window.history.replaceState(window.history.state, '', `${url.pathname}${url.search}${url.hash}`)
  return true
}
