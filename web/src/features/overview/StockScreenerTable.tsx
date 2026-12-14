import type { CSSProperties } from 'react'
import { SearchOutlined, StarFilled, StarOutlined } from '@ant-design/icons'
import { Button, Input, Segmented, Select, Space, Switch, Table, Tag, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { Link } from 'react-router-dom'
import { DataState } from '../../components/ui/DataState'
import { StatusBadge, type StatusTone } from '../../components/ui/StatusBadge'
import type { ScreenerItem, ScreenerPage, ScreenerScope, ScreenerSort, ScreenerStyle } from '../../types/api'
import { attentionRatingPresentation } from '../research/attentionRatingPresentation'

export interface ScreenerFilters {
  scope: ScreenerScope
  style: ScreenerStyle
  search: string
  industry: string | undefined
  rating: string | undefined
  excludeHardRisk: boolean
  sort: ScreenerSort
  page: number
  pageSize: number
}

interface StockScreenerTableProps {
  pageData: ScreenerPage | undefined
  isLoading: boolean
  isFetching: boolean
  isError: boolean
  filters: ScreenerFilters
  onFiltersChange: (next: Partial<ScreenerFilters>) => void
  onToggleWatchlist: (tsCode: string, name: string, currentlyInWatchlist: boolean) => void
  togglingCode: string | null
}

function formatPrice(value: number | null) {
  return value === null ? '—' : value.toFixed(2)
}

function formatChange(value: number | null) {
  if (value === null) return '—'
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
}

function formatPercent(value: number | null) {
  return value === null ? '—' : `${Math.round(value * 100)}%`
}

const RATING_OPTIONS = [
  { value: '强烈看多', label: '强烈看多' },
  { value: '看多', label: '看多' },
  { value: '中立', label: '中立' },
  { value: '看空', label: '看空' },
  { value: '强烈看空', label: '强烈看空' },
]

const STYLE_OPTIONS: Array<{ value: ScreenerStyle; label: string }> = [
  { value: 'balanced', label: '均衡综合' },
  { value: 'momentum', label: '趋势动量' },
  { value: 'value', label: '基本面价值' },
]

const STYLE_WEIGHT_HINTS: Record<ScreenerStyle, string> = {
  balanced: '技 50 · 基 30 · 估 20',
  momentum: '技 75 · 基 15 · 估 10',
  value: '技 25 · 基 45 · 估 30',
}

const SORT_OPTIONS: Array<{ value: ScreenerSort; label: string }> = [
  { value: 'score_desc', label: '综合分降序' },
  { value: 'change_desc', label: '涨幅降序' },
  { value: 'amount_desc', label: '成交额降序' },
  { value: 'hot_asc', label: '人气优先' },
  { value: 'coverage_desc', label: '覆盖率优先' },
]

export function StockScreenerTable({
  pageData,
  isLoading,
  isFetching,
  isError,
  filters,
  onFiltersChange,
  onToggleWatchlist,
  togglingCode,
}: StockScreenerTableProps) {
  const summary = pageData?.summary
  const scopeOptions: Array<{ value: ScreenerScope; label: string }> = [
    { value: 'all', label: `全量 A 股${summary ? ` (${summary.total_count})` : ''}` },
    { value: 'watchlist', label: `我的自选${summary ? ` (${summary.watchlist_count})` : ''}` },
    { value: 'csi300', label: `沪深 300${summary ? ` (${summary.csi300_count})` : ''}` },
    { value: 'high_score', label: `看多候选${summary ? ` (${summary.eligible_count})` : ''}` },
    { value: 'risk', label: `硬风险警示${summary ? ` (${summary.hard_risk_count})` : ''}` },
  ]

  const columns: ColumnsType<ScreenerItem> = [
    {
      title: '标的',
      key: 'stock',
      width: 205,
      fixed: 'left',
      render: (_, item) => (
        <Link className="candidate-link" to={`/workbench/${encodeURIComponent(item.ts_code)}`}>
          <Space size={6} wrap>
            <strong>{item.name}</strong>
            {item.hot_rank !== null && item.hot_rank <= 50 ? (
              <Tag color="volcano" style={{ margin: 0, fontSize: 10.5, lineHeight: '16px', borderRadius: 999 }}>#{item.hot_rank}</Tag>
            ) : null}
          </Space>
          <code>{item.ts_code}</code>
        </Link>
      ),
    },
    {
      title: '行业',
      dataIndex: 'industry_name',
      key: 'industry',
      width: 118,
      render: (value: string | null) =>
        value ? <span className="market-rankings__industry">{value}</span> : <Typography.Text type="secondary">未覆盖</Typography.Text>,
    },
    {
      title: '最新价 / 涨跌',
      key: 'quote',
      width: 148,
      render: (_, item) => {
        const cls =
          item.change_percent === null
            ? ''
            : item.change_percent > 0
              ? 'market-rankings__metric--up'
              : item.change_percent < 0
                ? 'market-rankings__metric--down'
                : ''
        return (
          <div className="screener-quote-cell">
            <span className="numeric">{formatPrice(item.latest_price)}</span>
            <span className={`numeric ${cls}`}>{formatChange(item.change_percent)}</span>
          </div>
        )
      },
    },
    {
      title: '综合评级',
      dataIndex: 'rating',
      key: 'rating',
      width: 114,
      render: (rating: string | null, item) => {
        if (!rating) return <Typography.Text type="secondary">待评分</Typography.Text>
        const presentation = attentionRatingPresentation(rating, item.score ?? undefined)
        return (
          <span
            className="candidate-rating"
            style={{ '--candidate-rating-color': presentation.color } as CSSProperties}
          >
            {presentation.label}
          </span>
        )
      },
    },
    {
      title: '分数',
      dataIndex: 'score',
      key: 'score',
      width: 78,
      render: (value: number | null) => (
        <span className="screener-score-num">{value === null ? '—' : value.toFixed(0)}</span>
      ),
    },
    {
      title: '覆盖率',
      dataIndex: 'coverage_rate',
      key: 'coverage',
      width: 80,
      render: (value: number | null) => <span className="numeric">{formatPercent(value)}</span>,
    },
    {
      title: '风险状态',
      key: 'risk',
      width: 255,
      render: (_, item) => (
        <>
          <StatusBadge tone={item.risk_status.tone as StatusTone}>{item.risk_status.label}</StatusBadge>
          <small className="risk-qualified">{item.risk_status.qualified_wording}</small>
        </>
      ),
    },
    {
      title: '操作',
      key: 'actions',
      width: 148,
      render: (_, item) => (
        <Space size={4}>
          <Link to={`/workbench/${encodeURIComponent(item.ts_code)}`}>
            <Button size="small" type="link">研究台</Button>
          </Link>
          <Button
            size="small"
            type="text"
            loading={togglingCode === item.ts_code}
            icon={item.in_watchlist ? <StarFilled style={{ color: '#f7c948' }} /> : <StarOutlined />}
            aria-label={item.in_watchlist ? `移出自选 ${item.name}` : `加入自选 ${item.name}`}
            onClick={() => onToggleWatchlist(item.ts_code, item.name, item.in_watchlist)}
          >
            {item.in_watchlist ? '已自选' : '自选'}
          </Button>
        </Space>
      ),
    },
  ]

  const items = pageData?.items ?? []

  return (
    <section className="content-panel screener-panel" aria-labelledby="screener-title">
      <div className="panel-heading">
        <h2 id="screener-title">全市场个股筛选</h2>
        <Segmented<ScreenerScope>
          value={filters.scope}
          options={scopeOptions}
          onChange={(scope) => onFiltersChange({ scope, page: 1 })}
        />
      </div>

      <div className="screener-style-bar" aria-label="评分策略切换">
        <Space size={12} align="center">
          <Typography.Text strong>评分策略</Typography.Text>
          <Segmented<ScreenerStyle>
            size="small"
            value={filters.style}
            options={STYLE_OPTIONS}
            onChange={(style) => onFiltersChange({ style, page: 1 })}
          />
          <Typography.Text type="secondary" className="screener-style-bar__hint">
            {STYLE_WEIGHT_HINTS[filters.style]}
          </Typography.Text>
        </Space>
      </div>

      <div className="screener-toolbar">
        <Input
          allowClear
          prefix={<SearchOutlined />}
          placeholder="600519 / 贵州茅台"
          value={filters.search}
          onChange={(event) => onFiltersChange({ search: event.target.value, page: 1 })}
          className="screener-toolbar__search"
          aria-label="搜索股票"
        />
        <Select
          allowClear
          showSearch
          placeholder="全部行业"
          value={filters.industry}
          onChange={(industry) => onFiltersChange({ industry, page: 1 })}
          options={(pageData?.industries ?? []).map((ind) => ({ value: ind, label: ind }))}
          className="screener-toolbar__select"
          aria-label="筛选行业"
        />
        <Select
          allowClear
          placeholder="全部评级"
          value={filters.rating}
          onChange={(rating) => onFiltersChange({ rating, page: 1 })}
          options={RATING_OPTIONS}
          className="screener-toolbar__select"
          aria-label="筛选评级"
        />
        <Select<ScreenerSort>
          value={filters.sort}
          onChange={(sort) => onFiltersChange({ sort, page: 1 })}
          options={SORT_OPTIONS}
          className="screener-toolbar__sort"
          aria-label="排序方式"
        />
        <Space size={6} className="screener-toolbar__switch">
          <Switch
            size="small"
            checked={filters.excludeHardRisk}
            onChange={(excludeHardRisk) => onFiltersChange({ excludeHardRisk, page: 1 })}
            aria-label="排除硬风险"
          />
          <Typography.Text type="secondary">排除硬风险</Typography.Text>
        </Space>
      </div>

      {isError ? (
        <DataState
          tone="error"
          title="选股列表暂时无法加载"
          detail="请稍后重试。"
        />
      ) : !isLoading && items.length === 0 ? (
        <DataState
          title="当前筛选条件下暂无个股数据"
          detail="可清空搜索或切换筛选条件。"
        />
      ) : (
        <Table<ScreenerItem>
          aria-label="全市场个股筛选表"
          rowKey="ts_code"
          columns={columns}
          dataSource={items}
          loading={isLoading || (isFetching && items.length === 0)}
          size="middle"
          scroll={{ x: 1120 }}
          pagination={{
            current: filters.page,
            pageSize: filters.pageSize,
            total: pageData?.total ?? 0,
            showSizeChanger: true,
            pageSizeOptions: ['20', '50', '100'],
            showTotal: (total, range) => `${range[0]}-${range[1]} / ${total.toLocaleString('zh-CN')}`,
            onChange: (page, pageSize) => onFiltersChange({ page, pageSize }),
          }}
        />
      )}
    </section>
  )
}
