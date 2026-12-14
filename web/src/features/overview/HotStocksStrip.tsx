import { useEffect, useState, type CSSProperties } from 'react'
import { FireOutlined, StarFilled, StarOutlined } from '@ant-design/icons'
import { Button, Segmented, Space, Tag } from 'antd'
import { Link } from 'react-router-dom'
import type { HotStockCategory, HotStockItem, HotStocksResult } from '../../types/api'
import { attentionRatingPresentation } from '../research/attentionRatingPresentation'

const TOP_DISPLAY_LIMIT = 10
export const MARQUEE_START_HOLD_MS = 2500

const CATEGORY_OPTIONS: Array<{ value: HotStockCategory; label: string }> = [
  { value: 'popularity', label: '东财人气' },
  { value: 'amount', label: '成交额榜' },
  { value: 'gainers', label: '涨幅活跃' },
  { value: 'high_score', label: '高分优先' },
]

interface HotStocksStripProps {
  data: HotStocksResult | undefined
  watchlistCodes: Set<string>
  onToggleWatchlist: (tsCode: string, name: string, currentlyInWatchlist: boolean) => void
  togglingCode: string | null
}

function formatChange(value: number | null): string {
  if (value === null) return '—'
  const sign = value > 0 ? '+' : ''
  return `${sign}${value.toFixed(2)}%`
}

function formatPrice(value: number | null): string {
  if (value === null) return '—'
  return value.toFixed(2)
}

function formatAmount(value: number | null): string {
  if (value === null) return ''
  if (value >= 1e8) return `${(value / 1e8).toFixed(1)}亿`
  if (value >= 1e4) return `${(value / 1e4).toFixed(0)}万`
  return `${value.toFixed(0)}`
}

export function HotStocksStrip({
  data,
  watchlistCodes,
  onToggleWatchlist,
  togglingCode,
}: HotStocksStripProps) {
  const [selected, setSelected] = useState<HotStockCategory>('popularity')
  const [hoverPaused, setHoverPaused] = useState(false)
  const [switchHolding, setSwitchHolding] = useState(true)

  const itemsByCat = data?.items
  const availableCategories = CATEGORY_OPTIONS.filter(
    (opt) => (itemsByCat?.[opt.value]?.length ?? 0) > 0,
  )
  const activeCategory: HotStockCategory =
    itemsByCat && (itemsByCat[selected]?.length ?? 0) > 0
      ? selected
      : (availableCategories[0]?.value ?? 'popularity')

  useEffect(() => {
    setSwitchHolding(true)
    const timer = window.setTimeout(() => {
      setSwitchHolding(false)
    }, MARQUEE_START_HOLD_MS)
    return () => window.clearTimeout(timer)
  }, [activeCategory])

  if (!itemsByCat || availableCategories.length === 0) {
    return null
  }

  const visibleCards: HotStockItem[] = (itemsByCat[activeCategory] ?? []).slice(0, TOP_DISPLAY_LIMIT)
  const shouldLoop = visibleCards.length > 1
  const effectivePaused = hoverPaused || switchHolding
  const durationSeconds = Math.max(24, Math.round(visibleCards.length * 3.8))

  const renderCard = (item: HotStockItem, clone: boolean) => {
    const inWatchlist = watchlistCodes.has(item.ts_code)
    const changeClass =
      item.change_percent === null
        ? ''
        : item.change_percent > 0
          ? 'market-rankings__metric--up'
          : item.change_percent < 0
            ? 'market-rankings__metric--down'
            : ''
    const ratingPres = item.rating ? attentionRatingPresentation(item.rating, item.score ?? undefined) : null
    return (
      <div className="hot-stock-card" key={`${activeCategory}-${clone ? 'clone-' : ''}${item.ts_code}`}>
        <div className="hot-stock-card__top">
          <span className="hot-stock-card__rank">#{item.rank}</span>
          {item.industry_name ? (
            <span className="hot-stock-card__industry">{item.industry_name}</span>
          ) : null}
          <Button
            size="small"
            type="text"
            tabIndex={clone ? -1 : undefined}
            className="hot-stock-card__star"
            loading={togglingCode === item.ts_code}
            icon={inWatchlist ? <StarFilled style={{ color: '#f7c948' }} /> : <StarOutlined />}
            aria-label={inWatchlist ? `移出自选 ${item.name}` : `加入自选 ${item.name}`}
            onClick={() => onToggleWatchlist(item.ts_code, item.name, inWatchlist)}
          />
        </div>
        <Link
          className="hot-stock-card__link"
          to={`/workbench/${encodeURIComponent(item.ts_code)}`}
          tabIndex={clone ? -1 : undefined}
        >
          <div className="hot-stock-card__identity">
            <strong>{item.name}</strong>
            <code>{item.ts_code}</code>
          </div>
          <div className="hot-stock-card__quote">
            <span className="numeric">{formatPrice(item.latest_price)}</span>
            <span className={`numeric ${changeClass}`}>{formatChange(item.change_percent)}</span>
            {item.amount ? <small className="numeric">{formatAmount(item.amount)}</small> : null}
          </div>
          <div className="hot-stock-card__footer">
            {ratingPres ? (
              <span
                className="candidate-rating"
                style={{ '--candidate-rating-color': ratingPres.color } as CSSProperties}
              >
                {ratingPres.label}{item.score !== null ? ` · ${item.score.toFixed(0)}` : ''}
              </span>
            ) : (
              <Tag style={{ margin: 0 }}>待评分</Tag>
            )}
            {item.hard_risk_triggered ? <Tag color="error" style={{ margin: 0 }}>硬风险</Tag> : null}
          </div>
        </Link>
      </div>
    )
  }

  return (
    <section className="content-panel hot-stocks-strip" aria-label="人气个股">
      <div className="hot-stocks-strip__header">
        <Space size={8} align="center">
          <FireOutlined className="hot-stocks-strip__fire" />
          <h2>人气个股</h2>
        </Space>
        <Segmented<HotStockCategory>
          size="small"
          value={activeCategory}
          options={availableCategories}
          onChange={(val) => {
            setSwitchHolding(true)
            setSelected(val)
          }}
        />
      </div>
      <div
        className={`hot-stocks-strip__viewport ${shouldLoop ? 'is-marquee' : ''}`}
        data-testid="hot-stocks-marquee"
        data-paused={effectivePaused ? 'true' : 'false'}
        data-hold={switchHolding ? 'true' : 'false'}
        onMouseEnter={() => setHoverPaused(true)}
        onMouseLeave={() => setHoverPaused(false)}
        onFocus={() => setHoverPaused(true)}
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
            setHoverPaused(false)
          }
        }}
      >
        <div
          key={activeCategory}
          className={`hot-stocks-strip__track ${shouldLoop ? 'is-looping' : ''} ${effectivePaused ? 'is-paused' : ''}`}
          style={{ '--marquee-duration': `${durationSeconds}s` } as CSSProperties}
        >
          <div className="hot-stocks-strip__group">
            {visibleCards.map((item) => renderCard(item, false))}
          </div>
          {shouldLoop ? (
            <div className="hot-stocks-strip__group" aria-hidden="true">
              {visibleCards.map((item) => renderCard(item, true))}
            </div>
          ) : null}
        </div>
      </div>
    </section>
  )
}
