import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Card, Statistic, message } from 'antd'
import { triggerWarmup } from '../../api/actions'
import { activateScoringStrategy, getScoringStrategies, getWarmupStatus } from '../../api/operations'
import { addWatchlistStock, getHotStocks, getStockScreener, removeWatchlistStock } from '../../api/stocks'
import { AppShell } from '../../components/layout/AppShell'
import type { ScreenerStyle } from '../../types/api'
import { HotStocksStrip } from './HotStocksStrip'
import { StockScreenerTable, type ScreenerFilters } from './StockScreenerTable'
import { WarmupStatusBar } from './WarmupStatusBar'

const STRATEGY_ID_BY_STYLE: Record<ScreenerStyle, string> = {
  momentum: 'attention_v4_short_momentum',
  balanced: 'attention_v4_a_share_balanced',
  value: 'attention_v4_value_lowvol',
}

const STYLE_BY_STRATEGY_ID: Record<string, ScreenerStyle> = {
  attention_v4_short_momentum: 'momentum',
  attention_v4_a_share_balanced: 'balanced',
  attention_v4_value_lowvol: 'value',
}

function useDebouncedValue<T>(value: T, delayMs: number): T {
  const [debounced, setDebounced] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs)
    return () => clearTimeout(timer)
  }, [value, delayMs])
  return debounced
}

function OverviewContent() {
  const queryClient = useQueryClient()
  const [messageApi, messageContext] = message.useMessage()
  const [filters, setFilters] = useState<Omit<ScreenerFilters, 'style'>>({
    scope: 'all',
    search: '',
    industry: undefined,
    rating: undefined,
    excludeHardRisk: false,
    sort: 'score_desc',
    page: 1,
    pageSize: 50,
  })
  const [localStyle, setLocalStyle] = useState<ScreenerStyle | null>(null)
  const [togglingCode, setTogglingCode] = useState<string | null>(null)
  const debouncedSearch = useDebouncedValue(filters.search, 180)

  const scoringQuery = useQuery({
    queryKey: ['scoring-strategies'],
    queryFn: ({ signal }) => getScoringStrategies(signal),
    staleTime: 30_000,
    retry: false,
  })

  const activeStyle: ScreenerStyle =
    localStyle ?? STYLE_BY_STRATEGY_ID[scoringQuery.data?.active_strategy_id ?? ''] ?? 'balanced'

  const stylePersistMutation = useMutation({
    mutationFn: activateScoringStrategy,
    onSuccess: (updated) => {
      queryClient.setQueryData(['scoring-strategies'], updated)
      setLocalStyle(null)
      void queryClient.invalidateQueries({ queryKey: ['runtime-config'] })
    },
  })

  const warmupQuery = useQuery({
    queryKey: ['warmup-status'],
    queryFn: ({ signal }) => getWarmupStatus(signal),
    staleTime: 0,
    refetchInterval: (q) => (q.state.data?.state === 'syncing' ? 2_500 : false),
    refetchIntervalInBackground: false,
  })

  const prevProgressKeyRef = useRef<string>('')
  useEffect(() => {
    const status = warmupQuery.data
    if (!status) return
    const key = `${status.state}:${status.stage}:${status.covered_count}:${status.scored_count}`
    if (prevProgressKeyRef.current && prevProgressKeyRef.current !== key) {
      if (status.state === 'ready' || status.state === 'offline_cached' || status.covered_count > 0) {
        void queryClient.invalidateQueries({ queryKey: ['screener'] })
        void queryClient.invalidateQueries({ queryKey: ['hot-stocks'] })
      }
    }
    prevProgressKeyRef.current = key
  }, [warmupQuery.data, queryClient])

  const screenerQuery = useQuery({
    queryKey: [
      'screener',
      filters.scope,
      activeStyle,
      debouncedSearch,
      filters.industry ?? '',
      filters.rating ?? '',
      filters.excludeHardRisk,
      filters.sort,
      filters.page,
      filters.pageSize,
    ],
    queryFn: ({ signal }) =>
      getStockScreener(
        {
          scope: filters.scope,
          style: activeStyle,
          q: debouncedSearch,
          industry: filters.industry,
          rating: filters.rating,
          excludeHardRisk: filters.excludeHardRisk,
          sort: filters.sort,
          page: filters.page,
          pageSize: filters.pageSize,
        },
        signal,
      ),
    staleTime: 20_000,
    placeholderData: (previous) => previous,
  })

  const hotQuery = useQuery({
    queryKey: ['hot-stocks'],
    queryFn: ({ signal }) => getHotStocks(20, signal),
    staleTime: 30_000,
  })

  const warmupMutation = useMutation({
    mutationFn: () => triggerWarmup(false),
    onSuccess: async (outcome) => {
      if (outcome.status === 'queued' || outcome.status === 'succeeded') {
        messageApi.success('已启动全市场极速同步')
        await warmupQuery.refetch()
      } else {
        messageApi.warning(`同步请求未被接受（${outcome.error_code ?? outcome.status}）`)
      }
    },
    onError: () => messageApi.error('同步请求失败，保留已有本地缓存'),
  })

  const watchlistMutation = useMutation({
    mutationFn: async ({ tsCode, name, currentlyInWatchlist }: { tsCode: string; name: string; currentlyInWatchlist: boolean }) => {
      setTogglingCode(tsCode)
      if (currentlyInWatchlist) {
        return removeWatchlistStock(tsCode)
      }
      return addWatchlistStock({ ts_code: tsCode, name })
    },
    onSuccess: async (_data, vars) => {
      messageApi.success(vars.currentlyInWatchlist ? `已移出自选 · ${vars.name}` : `已加入自选 · ${vars.name}`)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['screener'] }),
        queryClient.invalidateQueries({ queryKey: ['overview'] }),
        queryClient.invalidateQueries({ queryKey: ['stocks'] }),
      ])
    },
    onError: () => messageApi.error('更新自选状态失败，请稍后重试'),
    onSettled: () => setTogglingCode(null),
  })

  const updateFilters = (patch: Partial<ScreenerFilters>) => {
    const { style: nextStyle, ...rest } = patch
    if (nextStyle && nextStyle !== activeStyle) {
      setLocalStyle(nextStyle)
      stylePersistMutation.mutate(STRATEGY_ID_BY_STYLE[nextStyle])
    }
    if (Object.keys(rest).length > 0) {
      setFilters((prev) => ({ ...prev, ...rest }))
    }
  }

  const summary = screenerQuery.data?.summary
  const watchlistCodes = useMemo(() => {
    const set = new Set<string>()
    for (const item of screenerQuery.data?.items ?? []) {
      if (item.in_watchlist) set.add(item.ts_code)
    }
    return set
  }, [screenerQuery.data?.items])

  const handleToggleWatchlist = (tsCode: string, name: string, currentlyInWatchlist: boolean) => {
    watchlistMutation.mutate({ tsCode, name, currentlyInWatchlist })
  }

  return (
    <>
      {messageContext}
      <WarmupStatusBar
        status={warmupQuery.data}
        totalCount={summary?.total_count ?? 0}
        latestAsOf={summary?.latest_as_of ?? null}
        triggering={warmupMutation.isPending}
        onRefresh={() => warmupMutation.mutate()}
      />

      <section className="overview-metrics overview-metrics-grid" id="scan-status" aria-label="市场统计">
        <Card
          className="metric-card metric-card--interactive"
          onClick={() => updateFilters({ scope: 'all', rating: undefined, page: 1 })}
        >
          <Statistic title="全市场覆盖" value={summary?.total_count ?? 0} styles={{ content: { color: '#ffffff' } }} />
          <div className="metric-card__meta">
            <span>已评分 {(summary?.scored_count ?? 0).toLocaleString('zh-CN')}</span>
          </div>
        </Card>

        <Card
          className="metric-card metric-card--interactive"
          onClick={() => updateFilters({ scope: 'high_score', rating: undefined, page: 1 })}
        >
          <Statistic title="看多候选" value={summary?.eligible_count ?? 0} styles={{ content: { color: '#ff7880' } }} />
          <div className="metric-card__meta">
            <span>看多 / 强烈看多</span>
          </div>
        </Card>

        <Card
          className="metric-card metric-card--interactive"
          onClick={() => updateFilters({ scope: 'all', rating: '强烈看多', page: 1 })}
        >
          <Statistic title="强烈看多" value={summary?.strong_count ?? 0} styles={{ content: { color: '#ff5a62' } }} />
          <div className="metric-card__meta">
            <span>高确信看多</span>
          </div>
        </Card>

        <Card
          className="metric-card metric-card--interactive"
          onClick={() => updateFilters({ scope: 'risk', rating: undefined, page: 1 })}
        >
          <Statistic title="硬风险熔断" value={summary?.hard_risk_count ?? 0} styles={{ content: { color: '#4ee0a3' } }} />
          <div className="metric-card__meta">
            <span>已核查触发</span>
          </div>
        </Card>
      </section>

      <HotStocksStrip
        data={hotQuery.data}
        watchlistCodes={watchlistCodes}
        onToggleWatchlist={handleToggleWatchlist}
        togglingCode={togglingCode}
      />

      <StockScreenerTable
        pageData={screenerQuery.data}
        isLoading={screenerQuery.isLoading}
        isFetching={screenerQuery.isFetching}
        isError={screenerQuery.isError}
        filters={{ ...filters, style: activeStyle }}
        onFiltersChange={updateFilters}
        onToggleWatchlist={handleToggleWatchlist}
        togglingCode={togglingCode}
      />
    </>
  )
}

export function OverviewPage() {
  return <AppShell title="今日候选"><OverviewContent /></AppShell>
}
