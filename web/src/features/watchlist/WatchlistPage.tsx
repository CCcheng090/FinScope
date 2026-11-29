import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { message } from 'antd'

import { generateResearch, refreshStock } from '../../api/actions'
import { getMarketRankings, refreshMarketRankings } from '../../api/marketRankings'
import { markNotificationRead } from '../../api/notifications'
import { addWatchlistStock, removeWatchlistStock } from '../../api/stocks'
import { dataAdapter } from '../../app/dataBoundary'
import { AppShell } from '../../components/layout/AppShell'
import { ActionButton } from '../../components/ui/ActionButton'
import { DataState } from '../../components/ui/DataState'
import type { ActionOutcome, MarketRankingItem, MarketRankingType } from '../../types/api'
import { compactIndustryName, marketRankingColumnLabel, rankingColumnsFor, type MarketRankingColumn } from './marketRankingPresentation'

const rankingTabs: Array<{ key: MarketRankingType; label: string }> = [
  { key: 'gainers', label: '涨幅榜' },
  { key: 'losers', label: '跌幅榜' },
  { key: 'volume', label: '成交量榜' },
  { key: 'amount', label: '成交额榜' },
]

function formatAmount(value: number): string {
  if (Math.abs(value) >= 100_000_000) return `${(value / 100_000_000).toFixed(2)}亿`
  if (Math.abs(value) >= 10_000) return `${(value / 10_000).toFixed(2)}万`
  return value.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
}

function changeTone(value: number): 'up' | 'down' | undefined {
  return value > 0 ? 'up' : value < 0 ? 'down' : undefined
}

function renderRankingValue(item: MarketRankingItem, column: Exclude<MarketRankingColumn, 'stock' | 'action'>, key: string) {
  if (column === 'rank') return <td key={key} className="numeric">{item.rank}</td>
  if (column === 'industry') return <td key={key}><span className="market-rankings__industry">{compactIndustryName(item.industry_name)}</span></td>
  if (column === 'latest_price') return <td key={key} className="numeric">{item.latest_price.toFixed(2)}</td>
  if (column === 'volume') return <td key={key} className="numeric">{formatAmount(item.volume)}</td>
  if (column === 'amount') return <td key={key} className="numeric">{formatAmount(item.amount)}</td>
  const tone = changeTone(item.change_percent)
  return <td key={key} className={`numeric market-rankings__metric${tone ? ` market-rankings__metric--${tone}` : ''}`}>{item.change_percent.toFixed(2)}%</td>
}

function researchRunId(value: unknown): string | null {
  if (typeof value !== 'object' || value === null) return null
  const outcome = value as ActionOutcome
  return typeof outcome.details?.run_id === 'string' ? outcome.details.run_id : null
}

function researchNotificationId(value: unknown): string | null {
  if (typeof value !== 'object' || value === null) return null
  const outcome = value as ActionOutcome
  return typeof outcome.details?.notification_id === 'string' ? outcome.details.notification_id : null
}

export function WatchlistPage() {
  const queryClient = useQueryClient()
  const [search, setSearch] = useState('')
  const [rankingType, setRankingType] = useState<MarketRankingType>('gainers')
  const watchlistQuery = useQuery({ queryKey: ['stocks', 'watchlist'], queryFn: ({ signal }) => dataAdapter.getStocks('', true, signal), staleTime: 30_000 })
  const directoryQuery = useQuery({
    queryKey: ['stocks', 'directory-search', search],
    queryFn: ({ signal }) => dataAdapter.getStocks(search.trim(), undefined, signal),
    enabled: search.trim().length > 0,
    staleTime: 30_000,
  })
  const rankingsQuery = useQuery({ queryKey: ['market-rankings'], queryFn: ({ signal }) => getMarketRankings(signal), staleTime: 30_000 })
  const rankingRefresh = useMutation({
    mutationFn: refreshMarketRankings,
    onSettled: () => { void queryClient.invalidateQueries({ queryKey: ['market-rankings'] }) },
  })
  const invalidateStock = (tsCode: string) => {
    void queryClient.invalidateQueries({ queryKey: ['stocks'] })
    void queryClient.invalidateQueries({ queryKey: ['overview'] })
    void queryClient.invalidateQueries({ queryKey: ['health'] })
    void queryClient.invalidateQueries({ queryKey: ['workbench', tsCode] })
  }
  const invalidateResearch = (result: unknown) => {
    void queryClient.invalidateQueries({ queryKey: ['research-runs'] })
    const runId = researchRunId(result)
    if (runId) void queryClient.invalidateQueries({ queryKey: ['research-run', runId] })
  }
  const acknowledgeResearch = (result: unknown) => {
    invalidateResearch(result)
    message.success('深度研究简报已成功生成')
    const notificationId = researchNotificationId(result)
    if (notificationId) void markNotificationRead(notificationId).finally(() => {
      void queryClient.invalidateQueries({ queryKey: ['notifications'] })
      void queryClient.invalidateQueries({ queryKey: ['overview'] })
    })
  }
  const enabledCodes = new Set(watchlistQuery.data?.items.map((item) => item.ts_code) ?? [])
  const rankingItems = rankingsQuery.data?.items[rankingType] ?? []
  const rankingColumns = rankingColumnsFor(rankingType)

  return <AppShell title="自选股"><>
    <section className="content-panel">
      <div className="panel-heading"><div><p className="eyebrow">LOCAL WATCHLIST</p><h2>管理自选池</h2></div><p>主列表只显示已启用的自选股；移除不会删除缓存、评分卡或历史简报。</p></div>
      <div className="panel-body">
        <label className="stock-search"><span>股票名称或代码</span><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="例如：贵州茅台、600519" /></label>
        {search.trim() && (directoryQuery.isLoading ? <DataState title="正在查询本地股票目录" detail="没有发起 Provider 或 LLM 请求。" /> : directoryQuery.isError || !directoryQuery.data ? <DataState tone="error" title="股票目录暂时无法加载" detail="未触发数据刷新或研究工作流。" /> : directoryQuery.data.items.length === 0 ? <DataState title="未找到匹配股票" detail="可在系统与任务页手动更新股票目录；系统不会用演示数据补足结果。" /> : <div className="watchlist-list" aria-label="股票搜索结果">{directoryQuery.data.items.map((stock) => <article className="watchlist-row" key={stock.ts_code}><div><strong>{stock.name}</strong><code>{stock.ts_code}</code><small>{stock.enabled ? '已在自选池中。' : '尚未加入自选股；添加后才会进入缓存扫描范围。'}</small></div>{!stock.enabled && <div className="action-row"><ActionButton label="添加到自选股" pendingLabel="添加中" successFeedback="已加入自选池，正在初始化软风险数据。" action={() => addWatchlistStock(stock)} onSuccess={() => { void queryClient.invalidateQueries({ queryKey: ['stocks'] }); void queryClient.invalidateQueries({ queryKey: ['overview'] }) }} /></div>}</article>)}</div>)}
        <h3 className="section-title">我的自选池</h3>
        {watchlistQuery.isLoading ? <DataState title="正在读取自选池缓存" detail="没有发起 Provider 或 LLM 请求。" /> : watchlistQuery.isError || !watchlistQuery.data ? <DataState tone="error" title="自选股暂时无法加载" detail="未触发数据刷新或研究工作流。" /> : watchlistQuery.data.items.length === 0 ? <DataState title="自选池暂未添加股票" detail="请使用上方本地目录搜索后主动添加；系统不会展示非自选池股票。" /> : <div className="watchlist-list">{watchlistQuery.data.items.map((stock) => <article className="watchlist-row" key={stock.ts_code}><div><strong>{stock.name}</strong><code>{stock.ts_code}</code><small>已启用；仅研究辅助，不提供买卖指令。</small></div><div className="action-row"><ActionButton label="强制刷新数据" pendingLabel="刷新中" action={() => refreshStock(stock.ts_code)} onSuccess={() => invalidateStock(stock.ts_code)} /><ActionButton label="生成深度研究简报" pendingLabel="研究中" action={() => generateResearch(stock.ts_code)} onSuccess={acknowledgeResearch} showSuccessFeedback={false} /><ActionButton label="移除自选" pendingLabel="移除中" action={() => removeWatchlistStock(stock.ts_code)} onSuccess={() => invalidateStock(stock.ts_code)} /></div></article>)}</div>}
      </div>
    </section>

    <section className="content-panel market-rankings">
      <div className="panel-heading"><div><p className="eyebrow">MARKET RANKINGS</p><h2>市场排行榜</h2></div><div className="action-row"><span className="market-rankings__status">{rankingsQuery.data?.state ?? '正在读取缓存'}</span><button className="quiet-button" type="button" disabled={rankingRefresh.isPending} onClick={() => rankingRefresh.mutate()}>{rankingRefresh.isPending ? '刷新中' : '刷新排行榜'}</button></div></div>
      <div className="panel-body">
        <p className="market-rankings__notice">排行榜仅在点击“刷新排行榜”后调用 AKShare；页面加载、切换标签只读取本地 SQLite 缓存。</p>
        <div className="market-rankings__tabs" role="tablist" aria-label="市场排行榜类型">{rankingTabs.map((tab) => <button className={`market-rankings__tab${rankingType === tab.key ? ' market-rankings__tab--active' : ''}`} type="button" role="tab" aria-selected={rankingType === tab.key} key={tab.key} onClick={() => setRankingType(tab.key)}>{tab.label}</button>)}</div>
        {rankingsQuery.isLoading ? <DataState title="正在读取排行榜缓存" detail="没有发起 AKShare 或 LLM 请求。" /> : rankingsQuery.isError || !rankingsQuery.data ? <DataState tone="error" title="排行榜缓存暂时无法读取" detail="请稍后重试；系统不会用演示数据补足结果。" /> : rankingItems.length === 0 ? <DataState title={rankingsQuery.data.state === '来源不可用' ? '排行榜来源当前不可用' : '尚未刷新排行榜'} detail={rankingsQuery.data.state === '来源不可用' ? '已保留最近可用缓存（若存在）；请稍后主动重试。' : '点击“刷新排行榜”后才会从 AKShare 获取并缓存四类前十数据。'} /> : <div className="table-wrap"><table><thead><tr>{rankingColumns.map((column) => <th key={column}>{marketRankingColumnLabel(rankingType, column)}</th>)}</tr></thead><tbody>{rankingItems.map((item) => <tr key={`${rankingType}-${item.ts_code}`}>{rankingColumns.map((column) => {
          if (column === 'stock') return <td key={column}><Link className="candidate-link" to={`/watchlist/${item.ts_code}`}><strong>{item.name}</strong><code>{item.ts_code}</code></Link></td>
          if (column === 'action') return <td key={column}>{enabledCodes.has(item.ts_code) ? <span className="market-rankings__in-watchlist">已在自选池</span> : <ActionButton label="添加到自选股" pendingLabel="添加中" successFeedback="已加入自选池，正在初始化软风险数据。" action={() => addWatchlistStock(item)} onSuccess={() => { void queryClient.invalidateQueries({ queryKey: ['stocks'] }); void queryClient.invalidateQueries({ queryKey: ['overview'] }) }} />}</td>
          return renderRankingValue(item, column, column)
        })}</tr>)}</tbody></table></div>}
        {rankingsQuery.data?.checked_at && <small className="market-rankings__meta">来源：{rankingsQuery.data.source} · 最近检查：{new Date(rankingsQuery.data.checked_at).toLocaleString('zh-CN', { hour12: false })}{rankingsQuery.data.error_code ? ` · 最近错误：${rankingsQuery.data.error_code}` : ''}</small>}
        {rankingRefresh.data?.status !== 'succeeded' && rankingRefresh.data && <p className="market-rankings__error" role="status">刷新未完成；已保留原有缓存。请稍后重试。</p>}
      </div>
    </section>
  </></AppShell>
}
