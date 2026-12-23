import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react'
import { AuditOutlined, FileTextOutlined, ReloadOutlined, RightOutlined, StarFilled, StarOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Col, Descriptions, Divider, Modal, Row, Space, Tag, Tooltip, Typography, message, notification } from 'antd'
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom'
import { generateResearchAsync, refreshStock } from '../../api/actions'
import { getCurrentUser } from '../../api/auth'
import { ApiRequestError } from '../../api/client'
import { addWatchlistStock, getStockScreener, removeWatchlistStock } from '../../api/stocks'
import { useAuthStore } from '../../app/authStore'
import { dataAdapter } from '../../app/dataBoundary'
import { StockKlineChart } from '../../components/charts/StockKlineChart'
import { AppShell } from '../../components/layout/AppShell'
import { EvidenceDrawer } from '../../components/research/EvidenceDrawer'
import { DataState } from '../../components/ui/DataState'
import { StatusBadge, type StatusTone } from '../../components/ui/StatusBadge'
import { useResearchJobStream, type ResearchStreamConnectionMode } from '../../hooks/useResearchJobStream'
import type { JsonRecord, ResearchJob, Workbench, WorkbenchRecentBrief, WorkbenchTradingProfile } from '../../types/api'
import { displayValuationMultiple, displayValue, formatDate } from './format'
import { cacheAuditLabel, provenanceAuditLabel, sourceAuditSummary } from './sourceAuditSummary'
import { presentCandidateGap } from '../overview/candidatePresentation'
import { AttentionRatingGauge } from './AttentionRatingGauge'
import { attentionRatingPresentation } from './attentionRatingPresentation'
import { WorkbenchErrorBoundary } from './WorkbenchErrorBoundary'
import { formatSoftRiskCoverage } from './softRiskPresentation'
import { WorkbenchStockSwitcher } from './WorkbenchStockSwitcher'
import { loadRecentWorkbenchStocks, recordRecentWorkbenchStock } from './recentWorkbenchStocks'
import { presentRefreshError, presentResearchError } from './researchErrorPresentation'

function stateTone(state: string): StatusTone {
  if (state.includes('熔断') || state.includes('风险') || state === 'failed') return 'risk'
  if (state === 'available' || state === '已核查' || state === 'complete') return 'positive'
  if (state === 'partial' || state.includes('过期')) return 'watch'
  return 'uncovered'
}

const stateLabels: Record<string, string> = {
  available: '数据可用',
  partial: '部分可用',
  unavailable: '来源暂不可用',
  empty: '未返回数据',
  not_covered: '未覆盖',
  missing: '数据缺失',
}
function presentState(state: string) { return stateLabels[state] ?? state }

function asTextList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
}

function asNumber(value: unknown) {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

const factorLabels: Record<string, string> = {
  technical: '技术面',
  fundamental: '基本面',
  valuation: '估值',
  liquidity_position: '量位防线',
  risk_lowvol: '低波回撤',
  event: '公告与事件',
}

const policyLabels: Record<string, string> = {
  'attention-v4-short-momentum': '短线动量防追高（技55/量25/基10/估10）',
  'attention-v4-balanced': '中线防追高均衡（技40/量15/基25/估20）',
  'attention-v4-value-lowvol': '长线价值低波防守（基35/估25/波25/技15）',
}

const styleLabels: Record<string, string> = {
  momentum: '短线动量防追高（技55/量25/基10/估10）',
  balanced: '中线防追高均衡（技40/量15/基25/估20）',
  value: '长线价值低波防守（基35/估25/波25/技15）',
}

interface TechnicalVoteSummary {
  oscBear: number
  oscNeutral: number
  oscBull: number
  oscRating: string
  maBear: number
  maNeutral: number
  maBull: number
  maRating: string
  tvBear: number
  tvNeutral: number
  tvBull: number
  tvTotal: number
  tvRating: string
}

function extractTechnicalVotes(data: JsonRecord | null | undefined): TechnicalVoteSummary | null {
  const details = data?.factor_details
  if (!details || typeof details !== 'object' || Array.isArray(details)) return null
  const tech = (details as JsonRecord).technical
  if (!tech || typeof tech !== 'object' || Array.isArray(tech)) return null
  const rec = tech as JsonRecord
  const oscBear = asNumber(rec.osc_bear)
  const oscNeutral = asNumber(rec.osc_neutral)
  const oscBull = asNumber(rec.osc_bull)
  const maBear = asNumber(rec.ma_bear)
  const maNeutral = asNumber(rec.ma_neutral)
  const maBull = asNumber(rec.ma_bull)
  const tvBear = asNumber(rec.tv_bear)
  const tvNeutral = asNumber(rec.tv_neutral)
  const tvBull = asNumber(rec.tv_bull)
  const tvTotal = asNumber(rec.tv_total)
  if (
    oscBear === undefined || oscNeutral === undefined || oscBull === undefined
    || maBear === undefined || maNeutral === undefined || maBull === undefined
    || tvBear === undefined || tvNeutral === undefined || tvBull === undefined
    || tvTotal === undefined
  ) {
    return null
  }
  return {
    oscBear,
    oscNeutral,
    oscBull,
    oscRating: typeof rec.osc_rating === 'string' ? rec.osc_rating : '中立',
    maBear,
    maNeutral,
    maBull,
    maRating: typeof rec.ma_rating === 'string' ? rec.ma_rating : '中立',
    tvBear,
    tvNeutral,
    tvBull,
    tvTotal,
    tvRating: typeof rec.tv_rating === 'string' ? rec.tv_rating : '中立',
  }
}

function TechnicalVotesStrip({ votes }: { votes: TechnicalVoteSummary }) {
  const tiles = [
    { key: 'osc', title: '震荡指标', rating: votes.oscRating, bear: votes.oscBear, neutral: votes.oscNeutral, bull: votes.oscBull },
    { key: 'ma', title: '移动平均线', rating: votes.maRating, bear: votes.maBear, neutral: votes.maNeutral, bull: votes.maBull },
    { key: 'summary', title: '技术汇总', rating: votes.tvRating, bear: votes.tvBear, neutral: votes.tvNeutral, bull: votes.tvBull },
  ]
  return (
    <div className="tv-votes-strip" aria-label="技术指标投票汇总">
      {tiles.map((tile) => {
        const pres = attentionRatingPresentation(tile.rating, undefined)
        return (
          <div className="tv-votes-tile" key={tile.key}>
            <div className="tv-votes-tile__head">
              <span>{tile.title}</span>
              <span className="tv-votes-tile__badge" style={{ '--tile-rating-color': pres.color } as CSSProperties}>
                {pres.label}
              </span>
            </div>
            <div className="tv-votes-tile__counts">
              <div className="tv-votes-tile__bear"><span>看空</span><strong>{tile.bear}</strong></div>
              <div className="tv-votes-tile__neutral"><span>中立</span><strong>{tile.neutral}</strong></div>
              <div className="tv-votes-tile__bull"><span>看多</span><strong>{tile.bull}</strong></div>
            </div>
          </div>
        )
      })}
    </div>
  )
}

function ScoreCard({
  workbench,
  gapCount,
  onOpenEvidence,
}: {
  workbench: Workbench
  gapCount: number
  onOpenEvidence: () => void
}) {
  const data = workbench.scorecard.data
  const score = asNumber(data?.score)
  const coverage = asNumber(data?.coverage_rate)
  const ratingPresentation = attentionRatingPresentation(data?.rating, score)
  const tvVotes = extractTechnicalVotes(data)
  const factors = data?.factor_scores
  const factorEntries = factors && typeof factors === 'object' && !Array.isArray(factors)
    ? Object.entries(factors as JsonRecord).filter(([, value]) => asNumber(value) !== undefined)
    : []
  const countedFactors = factorEntries.map(([name]) => factorLabels[name] ?? name).join('、') || '暂无'
  const missingFactors = factors && typeof factors === 'object' && !Array.isArray(factors)
    ? Object.entries(factors as JsonRecord).filter(([, value]) => asNumber(value) === undefined).map(([name]) => factorLabels[name] ?? name).join('、') || '无'
    : '未保存'
  const policyText = typeof data?.policy_version === 'string' ? policyLabels[data.policy_version] : undefined
  const styleText = policyText ?? (typeof data?.style === 'string' && styleLabels[data.style] ? styleLabels[data.style] : displayValue(data?.style))
  const hardRiskTriggered = data?.hard_risk_triggered === true
  const riskStateLabel = displayValue(workbench.risk.state)
  const qualifiedRisk = typeof workbench.risk.qualified_status === 'string'
    ? workbench.risk.qualified_status
    : '风险核查未覆盖；数据缺失不代表无风险。'

  return (
    <Card
      className="workbench-score-card"
      style={{ '--rating-color': ratingPresentation.color } as CSSProperties}
      title="综合评级"
      extra={
        <Space size={6}>
          {hardRiskTriggered ? <Tag color="error" style={{ marginInlineEnd: 0 }}>硬风险熔断</Tag> : null}
          <Tag className="workbench-score-card__rating">{ratingPresentation.label}</Tag>
        </Space>
      }
    >
      <Row align="middle" gutter={[16, 12]} className="workbench-score-card__summary">
        <Col flex="1 1 130px">
          <div className="workbench-score-card__score" style={{ '--rating-color': ratingPresentation.color } as CSSProperties}>
            <span className="workbench-score-card__score-value">
              {score === undefined ? '—' : score.toLocaleString('zh-CN', { maximumFractionDigits: Number.isInteger(score) ? 0 : 1 })}
            </span>
            <span className="workbench-score-card__score-caption">确定性综合评分</span>
          </div>
        </Col>
        <Col flex="0 0 196px">
          <AttentionRatingGauge rating={data?.rating} score={score} />
        </Col>
      </Row>

      <Divider />

      <Descriptions size="small" column={1} className="workbench-score-card__details">
        <Descriptions.Item label="评分模式">{styleText}</Descriptions.Item>
        <Descriptions.Item label="数据覆盖率">{coverage === undefined ? '未覆盖/数据不足' : `${Math.round(coverage * 100)}%`}</Descriptions.Item>
        <Descriptions.Item label="评分状态">{workbench.scorecard.state === 'available' ? '评分卡已生成' : presentState(workbench.scorecard.state)}</Descriptions.Item>
      </Descriptions>

      {tvVotes ? <><Divider /><TechnicalVotesStrip votes={tvVotes} /></> : null}
      {factorEntries.length > 0 ? (
        <>
          <Divider />
          <div className="workbench-factor-list" aria-label="评分分项贡献">
            {factorEntries.map(([name, value]) => (
              <div key={name}>
                <span>{factorLabels[name] ?? name}</span>
                <strong>{displayValue(value)}</strong>
              </div>
            ))}
          </div>
        </>
      ) : null}

      <Typography.Paragraph className="workbench-qualified-copy" style={{ marginTop: 12 }}>
        计入：{countedFactors} · 未计入：{missingFactors}{tvVotes ? ` · 指标 ${tvVotes.tvTotal}/26` : ''}
      </Typography.Paragraph>

      <div
        className={`workbench-risk-sentinel ${hardRiskTriggered ? 'is-triggered' : ''}`}
        aria-label="风控边界状态"
      >
        <div className="workbench-risk-sentinel__head">
          <Space size={6}>
            <StatusBadge tone={hardRiskTriggered ? 'risk' : stateTone(riskStateLabel)}>
              {hardRiskTriggered ? '硬风险熔断' : `风控 · ${riskStateLabel}`}
            </StatusBadge>
            {gapCount > 0 ? <span className="workbench-risk-sentinel__gaps">{gapCount} 项未覆盖</span> : null}
          </Space>
          <Button type="link" size="small" className="workbench-risk-sentinel__action" onClick={onOpenEvidence}>
            核查详情
          </Button>
        </div>
        <p className="workbench-risk-sentinel__copy">{qualifiedRisk}</p>
      </div>
    </Card>
  )
}

function formatAmountYuan(value: number | null | undefined) {
  if (value === null || value === undefined || !Number.isFinite(value)) return '未覆盖'
  if (value >= 1e8) return `${(value / 1e8).toFixed(2)}亿`
  if (value >= 1e4) return `${(value / 1e4).toFixed(0)}万`
  return value.toLocaleString('zh-CN', { maximumFractionDigits: 0 })
}

function formatSignedPct(value: number | null | undefined) {
  if (value === null || value === undefined || !Number.isFinite(value)) return '未覆盖'
  return `${value > 0 ? '+' : ''}${value.toFixed(2)}%`
}

function formatPct(value: number | null | undefined) {
  if (value === null || value === undefined || !Number.isFinite(value)) return '未覆盖'
  return `${value.toFixed(1)}%`
}

function TradingBoundaryCard({ profile }: { profile: WorkbenchTradingProfile | null | undefined }) {
  if (!profile || profile.bar_count === 0) {
    return (
      <Card className="workbench-detail-card" title="交易边界与历史风控" extra={<Tag>未覆盖</Tag>}>
        <DataState title="日线缓存未覆盖" detail="暂未保存历史日线，无法计算 120 日区间位置、流动性与历史回撤。" />
      </Card>
    )
  }

  const zonePct = profile.zone_120d !== null && Number.isFinite(profile.zone_120d)
    ? Math.max(0, Math.min(100, Math.round(profile.zone_120d * 100)))
    : null
  const zoneTone = zonePct === null ? 'neutral' : zonePct >= 90 ? 'hot' : zonePct <= 25 ? 'cool' : 'mid'
  const zoneLabel = zonePct === null ? '未覆盖' : zonePct >= 90 ? '高位警惕' : zonePct <= 25 ? '低位区间' : '中枢区间'
  const chg5Tone = profile.chg_5d_pct === null ? 'flat' : profile.chg_5d_pct > 0 ? 'up' : profile.chg_5d_pct < 0 ? 'down' : 'flat'
  const limitPctLabel = profile.limit_ratio !== null ? `±${Math.round(profile.limit_ratio * 100)}%` : ''

  return (
    <Card
      className="workbench-detail-card trading-boundary-card"
      title="交易边界与历史风控"
      extra={
        <Space size={6}>
          {profile.low_liquidity_2e ? <Tag color="warning" style={{ marginInlineEnd: 0 }}>低流动性 &lt;2亿</Tag> : null}
          {profile.chase_high_warning ? <Tag color="error" style={{ marginInlineEnd: 0 }}>高位追高预警</Tag> : null}
          {!profile.low_liquidity_2e && !profile.chase_high_warning ? (
            <Tag color="default" style={{ marginInlineEnd: 0 }}>
              {profile.risk_window_bars > 0 ? `近 ${profile.risk_window_bars} 交易日` : `${profile.bar_count} 根日线`}
            </Tag>
          ) : null}
        </Space>
      }
    >
      <div className="trading-boundary__zone">
        <div className="trading-boundary__zone-head">
          <span>
            {profile.zone_window_bars > 0 ? `近 ${profile.zone_window_bars} 日价格位置` : '120 日价格位置'}
          </span>
          <Space size={8}>
            <span className={`trading-boundary__zone-badge is-${zoneTone}`}>
              {zonePct === null ? '未覆盖' : `${zonePct}% · ${zoneLabel}`}
            </span>
            <span className="trading-boundary__chg5">
              5日 <strong className={`stock-kline-chart__fact--${chg5Tone}`}>{formatSignedPct(profile.chg_5d_pct)}</strong>
            </span>
          </Space>
        </div>
        <div className="trading-boundary__track" aria-label="区间位置进度条">
          <div className={`trading-boundary__fill is-${zoneTone}`} style={{ width: `${zonePct ?? 0}%` }} />
          {zonePct !== null ? <span className={`trading-boundary__dot is-${zoneTone}`} style={{ left: `${zonePct}%` }} /> : null}
        </div>
      </div>

      <div className="trading-boundary__kpi-grid">
        <div className="trading-boundary__kpi">
          <span>20日均额</span>
          <strong className={profile.low_liquidity_2e ? 'is-warn' : ''}>{formatAmountYuan(profile.avg_amount_20d_yuan)}</strong>
          <small>{profile.low_liquidity_2e === true ? '低于2亿门槛' : profile.low_liquidity_2e === false ? '流动性达标' : '样本不足'}</small>
        </div>
        <div className="trading-boundary__kpi">
          <span>次日涨停 {limitPctLabel}</span>
          <strong className="stock-kline-chart__fact--up">
            {profile.next_limit_up !== null ? profile.next_limit_up.toFixed(2) : '—'}
          </strong>
          <small>交易所精确进位</small>
        </div>
        <div className="trading-boundary__kpi">
          <span>次日跌停 {limitPctLabel}</span>
          <strong className="stock-kline-chart__fact--down">
            {profile.next_limit_down !== null ? profile.next_limit_down.toFixed(2) : '—'}
          </strong>
          <small>含板块/ST 规则</small>
        </div>
      </div>

      <div className="trading-boundary__risk-grid" aria-label="四档历史波动与回撤">
        <div className="trading-boundary__risk-cell">
          <span>年化波动率</span>
          <strong>{formatPct(profile.ann_vol_pct)}</strong>
        </div>
        <div className="trading-boundary__risk-cell">
          <span>近1年最大回撤</span>
          <strong>{formatPct(profile.max_drawdown_pct)}</strong>
        </div>
        <div className="trading-boundary__risk-cell">
          <span>最差 5 日跌幅</span>
          <strong>{formatPct(profile.worst_5d_pct)}</strong>
        </div>
        <div className="trading-boundary__risk-cell">
          <span>最差 20 日跌幅</span>
          <strong>{formatPct(profile.worst_20d_pct)}</strong>
        </div>
      </div>
    </Card>
  )
}

function metric(value: unknown, suffix = '') {
  return typeof value === 'number' && Number.isFinite(value)
    ? `${value.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}${suffix}`
    : '—'
}

function displayState(sourceState: string, values: unknown[]) {
  if (sourceState !== 'available') return sourceState
  const covered = values.filter((value) => asNumber(value) !== undefined).length
  if (covered === values.length) return 'available'
  return covered > 0 ? 'partial' : 'missing'
}

function peerRangeLabel(percentile: number | undefined) {
  if (percentile === undefined) return '暂不适用'
  if (percentile < 0.25) return '行业较低区间'
  if (percentile > 0.75) return '行业较高区间'
  return '行业中等区间'
}

function peerSourceLabel(method: unknown) {
  if (method === 'sina_hq_node_exact_industry') return '新浪全市场估值快照'
  if (method === 'eastmoney_clist_exact_industry') return '东方财富全市场估值快照'
  if (method === 'tushare_daily_basic_exact_industry') return 'Tushare 全市场估值快照'
  return '已保存的估值快照'
}

function FundamentalAndPeerCard({
  workbench,
  onOpenEvidence,
}: {
  workbench: Workbench
  onOpenEvidence: () => void
}) {
  const financial = workbench.financial.data
  const valuation = workbench.valuation.data
  const revenue = asNumber(financial?.revenue_yoy)
  const profit = asNumber(financial?.net_profit_yoy)
  const roe = asNumber(financial?.roe)
  const margin = asNumber(financial?.net_profit_margin)
  const gross = asNumber(financial?.gross_profit_margin)
  const debt = asNumber(financial?.debt_to_asset)
  const current = asNumber(financial?.current_ratio)
  const quick = asNumber(financial?.quick_ratio)
  const cashRatio = asNumber(financial?.cash_ratio)
  const pe = asNumber(valuation?.pe_dynamic ?? valuation?.pe_ttm)
  const staticPe = asNumber(valuation?.pe_static)
  const pb = asNumber(valuation?.pb_mrq ?? valuation?.pb)
  const psMrq = asNumber(valuation?.ps_mrq)
  const psTtm = asNumber(valuation?.ps_ttm)

  const valuationItems = [['P/E(动)', pe], ['P/E(静)', staticPe], ['市净率(MRQ)', pb], ['市销率(MRQ)', psMrq], ['市销率(TTM)', psTtm]] as const
  const profitabilityItems = [['ROE(TTM)', roe], ['净利率', margin], ['毛利率', gross], ['营收同比', revenue], ['归母净利润同比', profit]] as const
  const healthItems = [['负债/资产', debt], ['流动比率', current], ['速动比率', quick], ['现金比率', cashRatio]] as const

  const columns = [
    ['估值倍数', displayState(workbench.valuation.state, valuationItems.map(([, value]) => value)), valuationItems.map(([label, value]) => [label, displayValuationMultiple(value)])],
    ['盈利能力', displayState(workbench.financial.state, profitabilityItems.map(([, value]) => value)), profitabilityItems.map(([label, value]) => [label, metric(value, '%')])],
    ['财务健康', displayState(workbench.financial.state, healthItems.map(([, value]) => value)), healthItems.map(([label, value]) => [label, metric(value, label === '负债/资产' ? '%' : '')])],
  ] as const

  const peerPe = asNumber(valuation?.pe_ttm ?? valuation?.pe_dynamic)
  const peerPb = asNumber(valuation?.pb ?? valuation?.pb_mrq)
  const pePercentile = asNumber(valuation?.industry_pe_percentile)
  const pbPercentile = asNumber(valuation?.industry_pb_percentile)
  const pePeers = asNumber(valuation?.pe_peer_count)
  const pbPeers = asNumber(valuation?.pb_peer_count)
  const verified = valuation?.source_verified === true
  const evidenceId = typeof valuation?.peer_evidence_source_id === 'string' && valuation.peer_evidence_source_id.trim()
    ? valuation.peer_evidence_source_id : undefined
  const industryName = typeof valuation?.industry_name === 'string' && valuation.industry_name.trim()
    ? valuation.industry_name : undefined
  const hasPeerComparison = workbench.valuation.state === 'available'
    && verified
    && Boolean(evidenceId)
    && Boolean(industryName)
    && (pePercentile !== undefined || pbPercentile !== undefined)

  const renderPeerBar = (label: string, value: number | undefined, percentile: number | undefined, peers: number | undefined) => {
    const pct = percentile !== undefined ? Math.max(0, Math.min(100, Math.round(percentile * 100))) : null
    const toneColor = percentile === undefined ? 'default' : percentile < 0.25 ? 'green' : percentile > 0.75 ? 'orange' : 'blue'
    return (
      <div className="peer-strip__item" key={label}>
        <div className="peer-strip__head">
          <span>
            {label} <strong>{displayValuationMultiple(value)}</strong>
          </span>
          <Tag color={toneColor} style={{ marginInlineEnd: 0 }}>{peerRangeLabel(percentile)}</Tag>
        </div>
        <div className="peer-strip__track">
          <div className="peer-strip__fill" style={{ width: `${pct ?? 0}%` }} />
        </div>
        <div className="peer-strip__foot">
          <span>{pct === null ? '分位暂不适用' : `行业分位 ${pct}%`}</span>
          <span>{peers === undefined ? '有效样本未保存' : `${label.startsWith('PE') ? 'PE' : 'PB'} 有效样本 ${peers} 家`}</span>
        </div>
      </div>
    )
  }

  return (
    <Card
      className="workbench-detail-card"
      title="基本面与行业估值"
      extra={hasPeerComparison ? <Button size="small" onClick={onOpenEvidence}>查看估值证据</Button> : null}
    >
      <div className="workbench-fundamental-columns">
        {columns.map(([title, state, items]) => (
          <div className="workbench-fundamental-col" key={title}>
            <div className="workbench-fundamental-col__head">
              <strong>{title}</strong>
              <StatusBadge tone={stateTone(state)}>{presentState(state)}</StatusBadge>
            </div>
            <div className="workbench-factor-list">
              {items.map(([label, value]) => (
                <div key={label}>
                  <span>{label}</span>
                  <strong>{value}</strong>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>

      <Divider style={{ margin: '14px 0 12px' }} />

      {hasPeerComparison ? (
        <div className="peer-strip" aria-label="同业估值分位">
          <div className="peer-strip__title-row">
            <Space size={8}>
              <Typography.Text strong>同行估值分位</Typography.Text>
              <Typography.Text type="secondary">行业：{industryName}</Typography.Text>
            </Space>
            <Typography.Text type="secondary" className="peer-strip__source">
              {formatDate(typeof valuation?.as_of === 'string' ? valuation.as_of : undefined)} · {peerSourceLabel(valuation?.valuation_method)}
            </Typography.Text>
          </div>
          <div className="peer-strip__grid">
            {renderPeerBar('PE(TTM)', peerPe, pePercentile, pePeers)}
            {renderPeerBar('PB', peerPb, pbPercentile, pbPeers)}
          </div>
        </div>
      ) : (
        <div className="peer-strip__empty">
          <Typography.Text type="secondary">同业估值分位：未覆盖（尚未保存完整同行估值快照，不作估算补充）</Typography.Text>
        </div>
      )}
    </Card>
  )
}

const verdictMeta: Record<string, { label: string; color: string }> = {
  bull: { label: '多头占优', color: 'volcano' },
  bear: { label: '空头占优', color: 'green' },
  draw: { label: '多空胶着', color: 'default' },
  insufficient_evidence: { label: '证据待补', color: 'gold' },
}

const riskLevelMeta: Record<string, { label: string; color: string }> = {
  low: { label: '低风险', color: 'green' },
  medium: { label: '中风险', color: 'blue' },
  high: { label: '高风险', color: 'orange' },
  critical: { label: '严重风险', color: 'red' },
}

function RecentBriefsCard({
  stockName,
  briefs,
}: {
  stockName: string
  briefs: WorkbenchRecentBrief[]
}) {
  return (
    <Card
      className="workbench-detail-card"
      title="历史研究简报"
      extra={
        <Space size={8}>
          <Tag style={{ marginInlineEnd: 0 }}>{briefs.length ? `${briefs.length} 份归档` : '暂无归档'}</Tag>
          <Link to="/briefs" className="workbench-briefs__all-link">全部简报</Link>
        </Space>
      }
    >
      {briefs.length === 0 ? (
        <div className="workbench-briefs__empty">
          <FileTextOutlined className="workbench-briefs__empty-icon" />
          <div>
            <strong>暂无 {stockName} 的研究简报</strong>
            <p>确认价格位置与风险边界后，点击右上角「生成深度研究简报」即可发起多智能体辩论分析并归档至此。</p>
          </div>
        </div>
      ) : (
        <div className="workbench-briefs__list">
          {briefs.map((brief) => {
            const debateIncomplete = brief.debate_complete === false
            const verdict = !debateIncomplete && brief.verdict_winner ? verdictMeta[brief.verdict_winner] : undefined
            const risk = brief.risk_level ? riskLevelMeta[brief.risk_level] : undefined
            const summaryText = debateIncomplete
              ? (brief.debate_integrity_note || '双边辩论未完成，已保留领域分析与可核验单边观点，本次不作多空比较。')
              : (brief.final_summary || '已归档结构化研究简报，点击查看完整多空辩论与冻结证据。')
            return (
              <Link
                key={brief.run_id}
                to={`/briefs/${encodeURIComponent(brief.run_id)}`}
                className="workbench-briefs__item"
              >
                <div className="workbench-briefs__item-head">
                  <Space size={6} wrap>
                    {debateIncomplete ? (
                      <Tag color="gold" style={{ marginInlineEnd: 0 }}>双边辩论未完成</Tag>
                    ) : verdict ? (
                      <Tag color={verdict.color} style={{ marginInlineEnd: 0 }}>{verdict.label}</Tag>
                    ) : null}
                    {risk ? <Tag color={risk.color} style={{ marginInlineEnd: 0 }}>{risk.label}</Tag> : null}
                    <span className="workbench-briefs__model">{brief.model_name}</span>
                  </Space>
                  <span className="workbench-briefs__time numeric">
                    {formatDate(brief.created_at)} <RightOutlined />
                  </span>
                </div>
                <p className="workbench-briefs__summary">{summaryText}</p>
              </Link>
            )
          })}
        </div>
      )}
    </Card>
  )
}

function SubtleCacheRefreshButton({ tsCode }: { tsCode: string }) {
  const queryClient = useQueryClient()
  const [messageApi, contextHolder] = message.useMessage()
  const refresh = useMutation({
    mutationFn: () => refreshStock(tsCode),
    onSuccess: async (outcome) => {
      if (['success', 'succeeded', 'completed'].includes(outcome.status)) {
        messageApi.success('单股缓存已刷新，正在读取最新本地数据。')
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ['workbench', tsCode] }),
          queryClient.invalidateQueries({ queryKey: ['daily-bars', tsCode] }),
          queryClient.invalidateQueries({ queryKey: ['screener'] }),
        ])
      } else {
        messageApi.warning(presentRefreshError(outcome.error_code))
      }
    },
    onError: () => messageApi.error('刷新请求失败；原有缓存未被替换。'),
  })
  return (
    <>
      {contextHolder}
      <Tooltip title="刷新单股日线、公告与风险缓存">
        <Button
          type="text"
          size="small"
          className="workbench-hero__refresh-icon"
          icon={<ReloadOutlined />}
          loading={refresh.isPending}
          aria-label="刷新单股缓存"
          onClick={() => refresh.mutate()}
        />
      </Tooltip>
    </>
  )
}

function ActionControls({
  tsCode,
  name,
  inWatchlist,
  isGenerating,
  onJobStarted,
  onResearchImmediateSuccess,
  onResearchFailure,
  onRefreshQuota,
}: {
  tsCode: string
  name: string
  inWatchlist: boolean
  isGenerating: boolean
  onJobStarted: (jobId: string) => void
  onResearchImmediateSuccess: (runId?: string) => void
  onResearchFailure: (errorCode?: string | null) => void
  onRefreshQuota: () => void
}) {
  const queryClient = useQueryClient()
  const authRequired = useAuthStore((state) => state.authRequired)
  const user = useAuthStore((state) => state.user)
  const isCloudRegularUser = authRequired && user?.role === 'user'
  const briefQuota = isCloudRegularUser && user?.brief_quota && !user.brief_quota.unlimited
    ? user.brief_quota
    : null
  const quotaRemaining = briefQuota ? (briefQuota.remaining ?? 0) : null
  const quotaExhausted = quotaRemaining !== null && quotaRemaining <= 0
  const [messageApi, contextHolder] = message.useMessage()
  const watchlist = useMutation({
    mutationFn: () => (inWatchlist ? removeWatchlistStock(tsCode) : addWatchlistStock({ ts_code: tsCode, name })),
    onSuccess: async () => {
      messageApi.success(inWatchlist ? `已移出自选 · ${name}` : `已加入自选 · ${name}`)
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['workbench', tsCode] }),
        queryClient.invalidateQueries({ queryKey: ['screener'] }),
      ])
    },
    onError: () => messageApi.error('更新自选状态失败，请稍后重试。'),
  })
  const research = useMutation({
    mutationFn: () => generateResearchAsync(tsCode),
    onSuccess: async (outcome) => {
      if (outcome.status === 'queued' && typeof outcome.details?.job_id === 'string') {
        onRefreshQuota()
        onJobStarted(outcome.details.job_id)
      } else if (['success', 'succeeded', 'completed'].includes(outcome.status)) {
        const runId = typeof outcome.details?.run_id === 'string' ? outcome.details.run_id : undefined
        onRefreshQuota()
        onResearchImmediateSuccess(runId)
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ['research-runs'] }),
          queryClient.invalidateQueries({ queryKey: ['notifications'] }),
          queryClient.invalidateQueries({ queryKey: ['workbench', tsCode] }),
        ])
      } else {
        onRefreshQuota()
        onResearchFailure(outcome.error_code ?? outcome.status)
      }
    },
    onError: (error) => {
      onRefreshQuota()
      onResearchFailure(error instanceof ApiRequestError ? error.code : 'llm_request_failed')
    },
  })
  const confirmResearch = () => {
    if (quotaExhausted) {
      Modal.info({
        title: '免费试用次数已用完',
        content: '当前账号的免费试用研究简报次数已全部使用，请联系项目维护者增加额度，或部署本地工作台配合自有 API Key 无限生成。',
        okText: '我知道了',
      })
      return
    }
    Modal.confirm({
      title: '生成深度研究简报？',
      content: isCloudRegularUser
        ? `将在后台补齐单股证据并调用云端托管大模型，本次预扣 1 次免费试用额度${quotaRemaining !== null ? `（当前剩余 ${quotaRemaining} 次）` : ''}，若生成失败或超时将自动退还。`
        : '将在后台补齐单股证据并调用大模型，提交后可自由浏览其他股票，完成后通过通知提醒。',
      okText: '确认生成',
      cancelText: '取消',
      onOk: () => research.mutateAsync(),
    })
  }
  return (
    <>
      {contextHolder}
      <Space className="workbench-action-controls">
        {briefQuota ? (
          <Tag color={quotaExhausted ? 'warning' : 'cyan'} className="workbench-quota-tag numeric">
            {quotaExhausted ? '试用额度已用完' : `试用剩余 ${quotaRemaining} / ${briefQuota.total}`}
          </Tag>
        ) : null}
        <Button
          icon={inWatchlist ? <StarFilled style={{ color: '#f7c948' }} /> : <StarOutlined />}
          onClick={() => watchlist.mutate()}
          loading={watchlist.isPending}
        >
          {inWatchlist ? '已加自选' : '加入自选'}
        </Button>
        <Button type="primary" onClick={confirmResearch} loading={research.isPending || isGenerating}>
          {isGenerating ? '正在生成简报…' : '生成深度研究简报'}
        </Button>
      </Space>
    </>
  )
}

function WorkbenchContent({ workbench }: { workbench: Workbench }) {
  const queryClient = useQueryClient()
  const navigate = useNavigate()
  const authRequired = useAuthStore((state) => state.authRequired)
  const user = useAuthStore((state) => state.user)
  const isCloudRegularUser = authRequired && user?.role === 'user'
  const [notificationApi, notificationContextHolder] = notification.useNotification()
  const [evidenceOpen, setEvidenceOpen] = useState(false)
  const [eventsExpanded, setEventsExpanded] = useState(false)
  const [activeJobId, setActiveJobId] = useState<string | null>(null)
  const notifiedJobsRef = useRef<Set<string>>(new Set())
  const quotaRequestSeqRef = useRef(0)

  const refreshCloudQuota = useCallback((signal?: AbortSignal) => {
    const snapshot = useAuthStore.getState()
    if (!snapshot.authRequired || snapshot.user?.role !== 'user' || !snapshot.accessToken) return
    const expectedUserId = snapshot.user.user_id
    const expectedToken = snapshot.accessToken
    const seq = ++quotaRequestSeqRef.current
    void queryClient.invalidateQueries({ queryKey: ['runtime-config'] })
    void getCurrentUser(signal)
      .then((fresh) => {
        if (seq !== quotaRequestSeqRef.current) return
        const current = useAuthStore.getState()
        if (
          !current.accessToken
          || current.accessToken !== expectedToken
          || current.user?.user_id !== expectedUserId
          || fresh.user_id !== expectedUserId
        ) {
          return
        }
        if (fresh.brief_quota) {
          current.updateBriefQuota(fresh.brief_quota)
        }
      })
      .catch(() => { /* ignore transient sync error */ })
  }, [queryClient])

  useEffect(() => {
    if (!isCloudRegularUser) return
    const controller = new AbortController()
    refreshCloudQuota(controller.signal)
    return () => {
      quotaRequestSeqRef.current += 1
      controller.abort()
    }
  }, [isCloudRegularUser, user?.user_id, workbench.identity.ts_code, refreshCloudQuota])

  useEffect(() => {
    setActiveJobId(null)
  }, [workbench.identity.ts_code, authRequired, user?.user_id])

  const notifyResearchSuccess = useCallback((stockName: string, runId?: string, key?: string) => {
    notificationApi.success({
      key,
      placement: 'topRight',
      duration: 8,
      showProgress: true,
      pauseOnHover: true,
      title: `${stockName} 研究简报已生成`,
      description: '结构化研究简报与冻结证据已归档，可随时查看。',
      actions: runId ? (
        <Button
          size="small"
          type="primary"
          onClick={() => {
            if (key) notificationApi.destroy(key)
            navigate(`/briefs/${encodeURIComponent(runId)}`)
          }}
        >
          查看简报
        </Button>
      ) : undefined,
    })
  }, [navigate, notificationApi])

  const notifyResearchFailure = useCallback((stockName: string, errorCode?: string | null, key?: string) => {
    const detail = presentResearchError(errorCode, { isCloudRegularUser })
    notificationApi.warning({
      key,
      placement: 'topRight',
      duration: 9,
      showProgress: true,
      pauseOnHover: true,
      title: `${stockName} · ${detail.title}`,
      description: detail.description,
      actions: detail.actionTo ? (
        <Button
          size="small"
          type="primary"
          onClick={() => {
            if (key) notificationApi.destroy(key)
            navigate(detail.actionTo!)
          }}
        >
          {detail.actionLabel ?? '前往查看'}
        </Button>
      ) : undefined,
    })
  }, [isCloudRegularUser, navigate, notificationApi])

  const handleTerminalJob = useCallback((job: ResearchJob) => {
    if (notifiedJobsRef.current.has(job.job_id)) return
    notifiedJobsRef.current.add(job.job_id)

    const stockName = job.name || workbench.identity.name
    if (job.status === 'succeeded') {
      void Promise.all([
        queryClient.invalidateQueries({ queryKey: ['research-runs'] }),
        queryClient.invalidateQueries({ queryKey: ['notifications'] }),
        queryClient.invalidateQueries({ queryKey: ['workbench', job.ts_code || workbench.identity.ts_code] }),
      ])
      refreshCloudQuota()
      notifyResearchSuccess(stockName, job.run_id ?? undefined, job.job_id)
    } else {
      void queryClient.invalidateQueries({ queryKey: ['notifications'] })
      refreshCloudQuota()
      notifyResearchFailure(stockName, job.error_code, job.job_id)
    }
    setActiveJobId((current) => (current === job.job_id ? null : current))
  }, [
    notifyResearchFailure,
    notifyResearchSuccess,
    queryClient,
    refreshCloudQuota,
    workbench.identity.name,
    workbench.identity.ts_code,
  ])

  const handleJobDiscovered = useCallback((discovered: ResearchJob) => {
    setActiveJobId((current) => current ?? discovered.job_id)
  }, [])

  const jobStream = useResearchJobStream({
    tsCode: workbench.identity.ts_code,
    activeJobId,
    onJobDiscovered: handleJobDiscovered,
    onTerminalJob: handleTerminalJob,
  })

  const isGeneratingCurrentStock = jobStream.isActive
  const streamModeLabel: Record<ResearchStreamConnectionMode, string> = {
    idle: '',
    sse: '实时推送',
    reconnecting: '断线重连中',
    polling: '自动轮询同步',
    stopped: '',
  }

  const riskGaps = asTextList(workbench.risk.gaps)
  const scorecardGaps = workbench.scorecard.gaps ?? []
  const allAuditGaps = Array.from(new Set([...scorecardGaps, ...riskGaps].map(presentCandidateGap)))
  const qualifiedRisk = typeof workbench.risk.qualified_status === 'string' ? workbench.risk.qualified_status : null
  const softRiskCoverage = formatSoftRiskCoverage(workbench.risk.soft_risk_coverage)
  const sourceStatusByDomain = Object.fromEntries(workbench.source_statuses.items.flatMap((item) => (typeof item.domain === 'string' && typeof item.availability === 'string' ? [[item.domain, item.availability]] : [])))
  const sourceById = Object.fromEntries(workbench.sources.items.map((source) => [source.source_id, source]))
  const auditSummary = sourceAuditSummary(workbench.source_statuses.items)
  const industryName = typeof workbench.industry.data?.industry_name === 'string' ? workbench.industry.data.industry_name : null
  const hasMissingProvenance = workbench.provenance.missing_source_ids.length > 0
  const recentBriefs = workbench.recent_briefs ?? []

  return (
    <>
      {notificationContextHolder}
      <section className="workbench-hero" aria-label="当前股票研究工作台">
        <div>
          <Space size={10} align="baseline">
            <Typography.Title level={2}>{workbench.identity.name}</Typography.Title>
            <Typography.Text className="workbench-hero__code">{workbench.identity.ts_code}</Typography.Text>
            {industryName ? <span className="market-rankings__industry">{industryName}</span> : null}
          </Space>
          <div className="workbench-hero__meta">
            <Typography.Text type="secondary">缓存 {formatDate(workbench.market.latest_data_at)}</Typography.Text>
            <SubtleCacheRefreshButton tsCode={workbench.identity.ts_code} />
            <button
              type="button"
              className={`workbench-audit-pill ${hasMissingProvenance ? 'is-partial' : ''}`}
              onClick={() => setEvidenceOpen(true)}
            >
              <AuditOutlined />
              <span>来源审计 · {auditSummary}</span>
            </button>
          </div>
        </div>
        <ActionControls
          tsCode={workbench.identity.ts_code}
          name={workbench.identity.name}
          inWatchlist={workbench.identity.enabled}
          isGenerating={isGeneratingCurrentStock}
          onJobStarted={(jobId) => {
            setActiveJobId(jobId)
            notificationApi.info({
              key: jobId,
              placement: 'topRight',
              duration: 4.5,
              title: `正在后台生成 ${workbench.identity.name} 研究简报`,
              description: '已提交多智能体深度分析，完成后将自动通知，期间可自由切换浏览其他股票。',
            })
          }}
          onResearchImmediateSuccess={(runId) => notifyResearchSuccess(workbench.identity.name, runId)}
          onResearchFailure={(errorCode) => notifyResearchFailure(workbench.identity.name, errorCode)}
          onRefreshQuota={refreshCloudQuota}
        />
      </section>

      {isGeneratingCurrentStock ? (
        <section className="workbench-live-progress" role="status" aria-live="polite" aria-label="研究简报实时生成进度">
          <div className="workbench-live-progress__main">
            <span className="workbench-live-progress__dot" aria-hidden="true" />
            <div className="workbench-live-progress__copy">
              <div className="workbench-live-progress__headline">
                <strong>{jobStream.stageLabel}</strong>
                <span className="workbench-live-progress__elapsed numeric">已用 {jobStream.elapsedSeconds} 秒</span>
                {streamModeLabel[jobStream.connectionMode] ? (
                  <Tag
                    color={jobStream.connectionMode === 'sse' ? 'green' : jobStream.connectionMode === 'reconnecting' ? 'gold' : 'blue'}
                    style={{ marginInlineEnd: 0 }}
                  >
                    {streamModeLabel[jobStream.connectionMode]}
                  </Tag>
                ) : null}
              </div>
              <p className="workbench-live-progress__hint">{jobStream.canLeaveCopy}</p>
            </div>
          </div>
        </section>
      ) : null}

      <div className="workbench-grid-main">
        <Card
          className="workbench-market-card"
          title="价格与成交量"
          extra={<Tag color={workbench.market.bars.length ? 'green' : 'default'}>{workbench.market.bars.length ? '缓存日线' : '未覆盖'}</Tag>}
        >
          <StockKlineChart tsCode={workbench.identity.ts_code} />
        </Card>
        <ScoreCard
          workbench={workbench}
          gapCount={allAuditGaps.length}
          onOpenEvidence={() => setEvidenceOpen(true)}
        />
      </div>

      <div className="workbench-grid-mid">
        <TradingBoundaryCard profile={workbench.trading_profile} />
        <FundamentalAndPeerCard workbench={workbench} onOpenEvidence={() => setEvidenceOpen(true)} />
      </div>

      <div className="workbench-grid-half">
        <RecentBriefsCard stockName={workbench.identity.name} briefs={recentBriefs} />

        <Card
          className="workbench-detail-card"
          title="公告与新闻时间线"
          extra={
            <StatusBadge tone={stateTone(workbench.verified_events.state)}>
              {workbench.verified_events.items.length ? `${workbench.verified_events.items.length} 条记录` : presentState(workbench.verified_events.state)}
            </StatusBadge>
          }
        >
          {workbench.verified_events.items.length ? (
            <>
              <div className="workbench-event-list">
                {(eventsExpanded ? workbench.verified_events.items : workbench.verified_events.items.slice(0, 3)).map((event, index) => {
                  const sourceId = typeof event.source_id === 'string' ? event.source_id : ''
                  const source = sourceById[sourceId]
                  const summary = typeof event.summary === 'string' && event.summary.trim() ? event.summary : source?.excerpt
                  return (
                    <div key={`${sourceId}-${index}`}>
                      <Typography.Text strong>{displayValue(event.title)}</Typography.Text>
                      <Typography.Paragraph>{summary?.trim() || '未提供摘要'}</Typography.Paragraph>
                      <Space>
                        <Typography.Text type="secondary" className="numeric">
                          {formatDate(typeof event.occurred_at === 'string' ? event.occurred_at : undefined)}
                        </Typography.Text>
                        {source?.url ? <a href={source.url} target="_blank" rel="noreferrer">查看原文</a> : <Typography.Text type="secondary">无原文链接</Typography.Text>}
                      </Space>
                    </div>
                  )
                })}
              </div>
              {workbench.verified_events.items.length > 3 ? (
                <Button type="link" onClick={() => setEventsExpanded((value) => !value)}>
                  {eventsExpanded ? '收起' : `展开全部 ${workbench.verified_events.items.length} 条`}
                </Button>
              ) : null}
            </>
          ) : (
            <Typography.Text type="secondary">未保存已验证公告或新闻；不代表不存在事件风险。</Typography.Text>
          )}
        </Card>
      </div>

      <EvidenceDrawer
        open={evidenceOpen}
        onClose={() => setEvidenceOpen(false)}
        sources={workbench.sources.items}
        missingSourceIds={workbench.provenance.missing_source_ids}
        sourceStatusByDomain={sourceStatusByDomain}
        auditMeta={{
          latestDataAt: workbench.market.latest_data_at,
          provenanceLabel: provenanceAuditLabel(workbench.provenance.state),
          cacheLabel: cacheAuditLabel(workbench.market.state),
          sourceSummary: auditSummary,
          riskState: displayValue(workbench.risk.state),
          qualifiedRisk: qualifiedRisk ?? '风险核查未覆盖；数据缺失不代表无风险。',
          riskPenalty: displayValue(workbench.scorecard.data?.risk_penalty),
          softRiskCoverage,
          gaps: allAuditGaps,
        }}
      />
    </>
  )
}

function WorkbenchRootResolver() {
  const recent = loadRecentWorkbenchStocks()
  const recentCode = recent[0]?.ts_code
  const watchlistQuery = useQuery({
    queryKey: ['stocks', 'watchlist'],
    queryFn: ({ signal }) => dataAdapter.getStocks('', true, signal),
    enabled: !recentCode,
    staleTime: 30_000,
  })
  const needsScreenerFallback = !recentCode && !watchlistQuery.isLoading && (watchlistQuery.data?.items.length ?? 0) === 0
  const screenerQuery = useQuery({
    queryKey: ['workbench-default-screener'],
    queryFn: ({ signal }) => getStockScreener({ page: 1, pageSize: 6, sort: 'hot_asc' }, signal),
    enabled: needsScreenerFallback,
    staleTime: 30_000,
  })

  if (recentCode) {
    return <Navigate to={`/workbench/${encodeURIComponent(recentCode)}`} replace />
  }
  const firstWatchlist = watchlistQuery.data?.items[0]?.ts_code
  if (firstWatchlist) {
    return <Navigate to={`/workbench/${encodeURIComponent(firstWatchlist)}`} replace />
  }
  const firstHot = screenerQuery.data?.items[0]?.ts_code
  if (firstHot) {
    return <Navigate to={`/workbench/${encodeURIComponent(firstHot)}`} replace />
  }
  if (watchlistQuery.isLoading || screenerQuery.isLoading) {
    return (
      <AppShell title="研究工作台">
        <WorkbenchStockSwitcher />
        <DataState title="正在打开研究工作台" detail="读取本地缓存中…" />
      </AppShell>
    )
  }
  return (
    <AppShell title="研究工作台">
      <WorkbenchStockSwitcher />
      <DataState
        title="暂未选择研究股票"
        detail="在上方搜索切股，或前往「今日候选」挑选任意 A 股。"
      />
    </AppShell>
  )
}

export function WorkbenchPage() {
  const { tsCode } = useParams()
  const query = useQuery({ queryKey: ['workbench', tsCode], queryFn: ({ signal }) => dataAdapter.getWorkbench(tsCode!, signal), enabled: Boolean(tsCode), staleTime: 30_000 })
  useEffect(() => {
    if (query.data?.identity.ts_code && query.data?.identity.name) {
      recordRecentWorkbenchStock(query.data.identity.ts_code, query.data.identity.name)
    }
  }, [query.data?.identity.ts_code, query.data?.identity.name])
  if (!tsCode) return <WorkbenchRootResolver />
  return (
    <AppShell title="研究工作台">
      <WorkbenchStockSwitcher currentTsCode={tsCode} />
      {query.isLoading ? (
        <DataState title="正在读取单股缓存" detail="加载中…" />
      ) : query.isError || !query.data ? (
        <DataState title="工作台暂时无法加载" detail="请稍后重试。" tone="error" />
      ) : (
        <WorkbenchErrorBoundary>
          <WorkbenchContent workbench={query.data} />
        </WorkbenchErrorBoundary>
      )}
    </AppShell>
  )
}
