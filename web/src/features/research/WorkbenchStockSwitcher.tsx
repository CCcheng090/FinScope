import { useEffect, useState } from 'react'
import { SearchOutlined, StarOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Button, Popover, Select, Spin, Typography } from 'antd'
import { Link, useNavigate } from 'react-router-dom'
import { getStockScreener } from '../../api/stocks'
import { dataAdapter } from '../../app/dataBoundary'
import { loadRecentWorkbenchStocks, type RecentWorkbenchStock } from './recentWorkbenchStocks'

interface WorkbenchStockSwitcherProps {
  currentTsCode?: string
}

export function WorkbenchStockSwitcher({ currentTsCode }: WorkbenchStockSwitcherProps) {
  const navigate = useNavigate()
  const [searchInput, setSearchInput] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [watchlistOpen, setWatchlistOpen] = useState(false)

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(searchInput.trim())
    }, 200)
    return () => window.clearTimeout(timer)
  }, [searchInput])

  const searchQuery = useQuery({
    queryKey: ['workbench-stock-search', debouncedQuery],
    queryFn: ({ signal }) => getStockScreener({ q: debouncedQuery, page: 1, pageSize: 12 }, signal),
    enabled: debouncedQuery.length > 0,
    staleTime: 30_000,
  })

  const watchlistQuery = useQuery({
    queryKey: ['stocks', 'watchlist'],
    queryFn: ({ signal }) => dataAdapter.getStocks('', true, signal),
    enabled: watchlistOpen,
    staleTime: 30_000,
  })

  const recentStocks: RecentWorkbenchStock[] = loadRecentWorkbenchStocks()
    .filter((item) => item.ts_code !== currentTsCode)
    .slice(0, 5)

  const searchOptions = (searchQuery.data?.items ?? []).map((item) => ({
    value: item.ts_code,
    label: `${item.name} (${item.ts_code})${item.industry_name ? ` · ${item.industry_name}` : ''}`,
  }))

  const watchlistContent = (
    <div className="workbench-switcher__popover" aria-label="我的自选快捷列表">
      {watchlistQuery.isLoading ? (
        <Spin size="small" />
      ) : (watchlistQuery.data?.items.length ?? 0) === 0 ? (
        <Typography.Text type="secondary">
          暂无自选股 · <Link to="/candidates" onClick={() => setWatchlistOpen(false)}>前往选股</Link>
        </Typography.Text>
      ) : (
        watchlistQuery.data?.items.map((stock) => (
          <Link
            key={stock.ts_code}
            className="workbench-switcher__wl-item"
            to={`/workbench/${encodeURIComponent(stock.ts_code)}`}
            onClick={() => setWatchlistOpen(false)}
          >
            <span>{stock.name}</span>
            <code>{stock.ts_code}</code>
          </Link>
        ))
      )}
    </div>
  )

  return (
    <div className="workbench-switcher" aria-label="研究工作台快速切股栏">
      <div className="workbench-switcher__controls">
        <Select
          showSearch
          allowClear
          className="workbench-switcher__search"
          aria-label="搜索切换股票"
          placeholder="600519 / 贵州茅台"
          suffixIcon={<SearchOutlined aria-hidden="true" />}
          filterOption={false}
          value={null}
          searchValue={searchInput}
          onSearch={setSearchInput}
          options={searchOptions}
          loading={searchQuery.isFetching}
          notFoundContent={
            debouncedQuery.length === 0
              ? '输入代码或名称'
              : searchQuery.isFetching
                ? <Spin size="small" />
                : '无匹配标的'
          }
          onSelect={(value: string | null) => {
            if (!value) return
            setSearchInput('')
            setDebouncedQuery('')
            void navigate(`/workbench/${encodeURIComponent(value)}`)
          }}
        />
        <Popover
          content={watchlistContent}
          title="我的自选"
          trigger="click"
          placement="bottomLeft"
          open={watchlistOpen}
          onOpenChange={setWatchlistOpen}
        >
          <Button icon={<StarOutlined aria-hidden="true" />}>我的自选</Button>
        </Popover>
      </div>

      {recentStocks.length > 0 ? (
        <div className="workbench-switcher__recent" aria-label="最近研究股票">
          <span className="workbench-switcher__recent-label">最近</span>
          {recentStocks.map((stock) => (
            <Link
              key={stock.ts_code}
              to={`/workbench/${encodeURIComponent(stock.ts_code)}`}
              className={`workbench-switcher__chip${stock.ts_code === currentTsCode ? ' workbench-switcher__chip--active' : ''}`}
            >
              <span>{stock.name}</span>
            </Link>
          ))}
        </div>
      ) : null}
    </div>
  )
}
