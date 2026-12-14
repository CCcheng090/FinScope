import { useEffect, useState, type CSSProperties } from 'react'
import { ReloadOutlined, StarFilled, StarOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Card, Col, Descriptions, Divider, Modal, Row, Space, Tag, Tooltip, Typography, message } from 'antd'
import { Link, Navigate, useParams } from 'react-router-dom'
import { generateResearchAsync, refreshStock } from '../../api/actions'
import { getResearchJob } from '../../api/research'
import { addWatchlistStock, getStockScreener, removeWatchlistStock } from '../../api/stocks'
import { dataAdapter } from '../../app/dataBoundary'
import { StockKlineChart } from '../../components/charts/StockKlineChart'
import { OptionalRadarChart } from '../../components/charts/OptionalRadarChart'
import { AppShell } from '../../components/layout/AppShell'
import { EvidenceDrawer } from '../../components/research/EvidenceDrawer'
import { DataState } from '../../components/ui/DataState'
import { StatusBadge, type StatusTone } from '../../components/ui/StatusBadge'
import type { JsonRecord, Workbench } from '../../types/api'
import { displayValuationMultiple, displayValue, formatDate } from './format'
import { cacheAuditLabel, provenanceAuditLabel, sourceAuditSummary } from './sourceAuditSummary'
import { presentCandidateGap } from '../overview/candidatePresentation'
import { AttentionRatingGauge } from './AttentionRatingGauge'
import { attentionRatingPresentation } from './attentionRatingPresentation'
import { WorkbenchErrorBoundary } from './WorkbenchErrorBoundary'
import { formatSoftRiskCoverage } from './softRiskPresentation'
import { WorkbenchStockSwitcher } from './WorkbenchStockSwitcher'
import { loadRecentWorkbenchStocks, recordRecentWorkbenchStock } from './recentWorkbenchStocks'

function stateTone(state: string): StatusTone {
  if (state.includes('熔断') || state.includes('风险') || state === 'failed') return 'risk'
  if (state === 'available' || state === '已核查' || state === 'complete') return 'positive'
  if (state === 'partial' || state.includes('过期')) return 'watch'
  return 'uncovered'
}

const stateLabels: Record<string, string> = { available: '数据可用', partial: '部分可用', unavailable: '来源暂不可用', empty: '未返回数据', not_covered: '未覆盖', missing: '数据缺失' }
function presentState(state: string) { return stateLabels[state] ?? state }

function asTextList(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
}

function asNumber(value: unknown) {
  return typeof value === 'number' && Number.isFinite(value) ? value : undefined
}

function GapList({ gaps }: { gaps: string[] }) {
  if (gaps.length === 0) return <Typography.Text type="secondary">未保存额外缺口说明；不据此推定数据完整。</Typography.Text>
  return <ul className="workbench-gap-list">{gaps.map((gap) => <li key={gap}>{presentCandidateGap(gap)}</li>)}</ul>
}

const factorLabels: Record<string, string> = {
  technical: '技术面',
  fundamental: '基本面',
  valuation: '估值',
  event: '公告与事件',
}

const styleLabels: Record<string, string> = {
  balanced: '均衡综合（技50/基30/估20）',
  momentum: '趋势动量（技75/基15/估10）',
  value: '基本面价值（技25/基45/估30）',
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

function ScoreCard({ workbench }: { workbench: Workbench }) {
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
  const styleText = typeof data?.style === 'string' && styleLabels[data.style] ? styleLabels[data.style] : displayValue(data?.style)

  return (
    <Card
      className="workbench-score-card"
      style={{ '--rating-color': ratingPresentation.color } as CSSProperties}
      title="综合评级"
      extra={
        <Space size={6}>
          {data?.hard_risk_triggered === true ? <Tag color="error" style={{ marginInlineEnd: 0 }}>硬风险熔断</Tag> : null}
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
        {data?.hard_risk_triggered !== undefined ? <Descriptions.Item label="硬风险熔断">{displayValue(data.hard_risk_triggered)}</Descriptions.Item> : null}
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
      {workbench.scorecard.gaps?.length ? <><Divider /><GapList gaps={workbench.scorecard.gaps} /></> : null}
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

function FinancialInsightPanel({ workbench }: { workbench: Workbench }) {
  const financial = workbench.financial.data
  const valuation = workbench.valuation.data
  const revenue = asNumber(financial?.revenue_yoy), profit = asNumber(financial?.net_profit_yoy), roe = asNumber(financial?.roe), margin = asNumber(financial?.net_profit_margin), gross = asNumber(financial?.gross_profit_margin)
  const debt = asNumber(financial?.debt_to_asset), current = asNumber(financial?.current_ratio), quick = asNumber(financial?.quick_ratio), cashRatio = asNumber(financial?.cash_ratio)
  const pe = asNumber(valuation?.pe_dynamic ?? valuation?.pe_ttm), staticPe = asNumber(valuation?.pe_static), pb = asNumber(valuation?.pb_mrq ?? valuation?.pb), psMrq = asNumber(valuation?.ps_mrq), psTtm = asNumber(valuation?.ps_ttm)
  const valuationItems = [['P/E(动)', pe], ['P/E(静)', staticPe], ['市净率(MRQ)', pb], ['市销率(MRQ)', psMrq], ['市销率(TTM)', psTtm]] as const
  const profitabilityItems = [['ROE(TTM)', roe], ['净利率', margin], ['毛利率', gross], ['营收同比', revenue], ['归母净利润同比', profit]] as const
  const healthItems = [['负债/资产', debt], ['流动比率', current], ['速动比率', quick], ['现金比率', cashRatio]] as const
  const cards = [
    ['估值', displayState(workbench.valuation.state, valuationItems.map(([, value]) => value)), valuationItems.map(([label, value]) => [label, displayValuationMultiple(value)])],
    ['盈利能力', displayState(workbench.financial.state, profitabilityItems.map(([, value]) => value)), profitabilityItems.map(([label, value]) => [label, metric(value, label === 'ROE(TTM)' || label === '净利率' || label === '毛利率' || label === '营收同比' || label === '归母净利润同比' ? '%' : '')])],
    ['财务健康', displayState(workbench.financial.state, healthItems.map(([, value]) => value)), healthItems.map(([label, value]) => [label, metric(value, label === '负债/资产' ? '%' : '')])],
  ] as const

  return (
    <Card className="workbench-detail-card" title="基本面分析">
      <div className="workbench-fundamental-grid">
        {cards.map(([title, state, items]) => (
          <Card size="small" className="workbench-subcard" key={title} title={title} extra={<StatusBadge tone={stateTone(state)}>{presentState(state)}</StatusBadge>}>
            <div className="workbench-factor-list">
              {items.map(([label, value]) => (
                <div key={label}>
                  <span>{label}</span>
                  <strong>{value}</strong>
                </div>
              ))}
            </div>
          </Card>
        ))}
      </div>
    </Card>
  )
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

function PeerComparisonCard({ workbench, onOpenEvidence }: { workbench: Workbench; onOpenEvidence: () => void }) {
  const valuation = workbench.valuation.data
  const pe = asNumber(valuation?.pe_ttm ?? valuation?.pe_dynamic)
  const pb = asNumber(valuation?.pb ?? valuation?.pb_mrq)
  const pePercentile = asNumber(valuation?.industry_pe_percentile)
  const pbPercentile = asNumber(valuation?.industry_pb_percentile)
  const pePeers = asNumber(valuation?.pe_peer_count)
  const pbPeers = asNumber(valuation?.pb_peer_count)
  const verified = valuation?.source_verified === true
  const evidenceId = typeof valuation?.peer_evidence_source_id === 'string' && valuation.peer_evidence_source_id.trim()
    ? valuation.peer_evidence_source_id : undefined
  const industryName = typeof valuation?.industry_name === 'string' && valuation.industry_name.trim()
    ? valuation.industry_name : undefined
  const hasComparableMetric = pePercentile !== undefined || pbPercentile !== undefined

  if (workbench.valuation.state !== 'available' || !verified || !evidenceId || !industryName || !hasComparableMetric) {
    return (
      <Card className="workbench-detail-card" title="同业比较" extra={<Tag>数据不足</Tag>}>
        <DataState title="同业比较数据不足" detail="尚未保存完整同行估值快照，不作估算补充。" />
      </Card>
    )
  }

  const peerMetric = (label: string, value: number | undefined, percentile: number | undefined, peers: number | undefined) => (
    <div className="peer-comparison-card__metric" key={label}>
      <div className="peer-comparison-card__metric-heading">
        <Typography.Text type="secondary">{label}</Typography.Text>
        <Tag color={percentile === undefined ? 'default' : percentile < 0.25 ? 'green' : percentile > 0.75 ? 'orange' : 'blue'}>
          {peerRangeLabel(percentile)}
        </Tag>
      </div>
      <Typography.Text className="peer-comparison-card__multiple">{displayValuationMultiple(value)}</Typography.Text>
      <div className="peer-comparison-card__percentile">
        {percentile === undefined ? '分位暂不适用' : `行业分位 ${Math.round(percentile * 100)}%`}
      </div>
      <Typography.Text type="secondary">
        {peers === undefined ? '有效样本未保存' : `${label.startsWith('PE') ? 'PE' : 'PB'} 有效样本 ${peers} 家`}
      </Typography.Text>
    </div>
  )

  return (
    <Card className="workbench-detail-card peer-comparison-card" title="同业比较" extra={<Tag color="green">已验证数据</Tag>}>
      <div className="peer-comparison-card__header">
        <div>
          <Typography.Text strong>同行估值分位</Typography.Text>
          <Typography.Paragraph type="secondary">行业：{industryName}</Typography.Paragraph>
        </div>
        <Button size="small" onClick={onOpenEvidence}>查看估值证据</Button>
      </div>
      <div className="peer-comparison-card__metrics">
        {peerMetric('PE(TTM)', pe, pePercentile, pePeers)}
        {peerMetric('PB', pb, pbPercentile, pbPeers)}
      </div>
      <Typography.Paragraph className="peer-comparison-card__note">
        {formatDate(typeof valuation?.as_of === 'string' ? valuation.as_of : undefined)} · {peerSourceLabel(valuation?.valuation_method)}
      </Typography.Paragraph>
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
        messageApi.warning(`刷新未完成（${outcome.error_code ?? outcome.status}）；保留原有缓存。`)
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
  onJobStarted,
}: {
  tsCode: string
  name: string
  inWatchlist: boolean
  onJobStarted: (jobId: string) => void
}) {
  const queryClient = useQueryClient()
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
        onJobStarted(outcome.details.job_id)
        messageApi.success('深度研究简报已在后台启动，完成后自动提醒。')
      } else if (['success', 'succeeded', 'completed'].includes(outcome.status)) {
        messageApi.success('研究简报已生成并归档。')
        await queryClient.invalidateQueries({ queryKey: ['research-runs'] })
      } else {
        messageApi.warning(`研究简报未完成（${outcome.error_code ?? outcome.status}）；原有归档未被替换。`)
      }
    },
    onError: () => messageApi.error('生成研究简报失败；评分卡和缓存数据未被修改。'),
  })
  const confirmResearch = () => {
    Modal.confirm({
      title: '生成深度研究简报？',
      content: '将在后台补齐单股证据并调用大模型，提交后可自由浏览其他股票，完成后通过顶部通知提醒。',
      okText: '确认生成',
      cancelText: '取消',
      onOk: () => research.mutateAsync(),
    })
  }
  return (
    <>
      {contextHolder}
      <Space className="workbench-action-controls">
        <Button
          icon={inWatchlist ? <StarFilled style={{ color: '#f7c948' }} /> : <StarOutlined />}
          onClick={() => watchlist.mutate()}
          loading={watchlist.isPending}
        >
          {inWatchlist ? '已加自选' : '加入自选'}
        </Button>
        <Button type="primary" onClick={confirmResearch} loading={research.isPending}>
          生成深度研究简报
        </Button>
      </Space>
    </>
  )
}

function WorkbenchContent({ workbench }: { workbench: Workbench }) {
  const queryClient = useQueryClient()
  const [evidenceOpen, setEvidenceOpen] = useState(false)
  const [eventsExpanded, setEventsExpanded] = useState(false)
  const [activeJobId, setActiveJobId] = useState<string | null>(null)
  const jobQuery = useQuery({
    queryKey: ['research-job', activeJobId],
    queryFn: ({ signal }) => getResearchJob(activeJobId!, signal),
    enabled: Boolean(activeJobId),
    staleTime: 0,
    refetchInterval: (q) => (q.state.data && ['queued', 'running'].includes(q.state.data.status) ? 2_500 : false),
  })
  useEffect(() => {
    if (jobQuery.data?.status === 'succeeded') {
      void Promise.all([
        queryClient.invalidateQueries({ queryKey: ['research-runs'] }),
        queryClient.invalidateQueries({ queryKey: ['notifications'] }),
        queryClient.invalidateQueries({ queryKey: ['workbench', workbench.identity.ts_code] }),
      ])
    }
  }, [jobQuery.data?.status, queryClient, workbench.identity.ts_code])

  const riskGaps = asTextList(workbench.risk.gaps)
  const qualifiedRisk = typeof workbench.risk.qualified_status === 'string' ? workbench.risk.qualified_status : null
  const softRiskCoverage = formatSoftRiskCoverage(workbench.risk.soft_risk_coverage)
  const radar = workbench.risk.radar
  const sourceStatusByDomain = Object.fromEntries(workbench.source_statuses.items.flatMap((item) => (typeof item.domain === 'string' && typeof item.availability === 'string' ? [[item.domain, item.availability]] : [])))
  const sourceById = Object.fromEntries(workbench.sources.items.map((source) => [source.source_id, source]))
  const auditSummary = sourceAuditSummary(workbench.source_statuses.items)
  const industryName = typeof workbench.industry.data?.industry_name === 'string' ? workbench.industry.data.industry_name : null

  return (
    <>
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
          </div>
        </div>
        <ActionControls
          tsCode={workbench.identity.ts_code}
          name={workbench.identity.name}
          inWatchlist={workbench.identity.enabled}
          onJobStarted={(jobId) => setActiveJobId(jobId)}
        />
      </section>

      {activeJobId && jobQuery.data ? (
        <div className="workbench-job-banner">
          {jobQuery.data.status === 'succeeded' ? (
            <Alert
              type="success"
              showIcon
              title={`${workbench.identity.name} 深度研究简报已生成并归档`}
              action={jobQuery.data.run_id ? <Link to={`/briefs/${encodeURIComponent(jobQuery.data.run_id)}`}><Button size="small" type="primary">查看简报</Button></Link> : null}
            />
          ) : jobQuery.data.status === 'failed' ? (
            <Alert
              type="warning"
              showIcon
              closable
              onClose={() => setActiveJobId(null)}
              title={`简报未完成（${jobQuery.data.error_code ?? 'failed'}）；原有评分卡与缓存未被修改。`}
            />
          ) : (
            <Alert
              type="info"
              showIcon
              title={`正在后台生成 ${workbench.identity.name} 深度研究简报… 完成后自动提醒。`}
            />
          )}
        </div>
      ) : null}

      <div className="workbench-grid-main">
        <Card
          className="workbench-market-card"
          title="价格与成交量"
          extra={<Tag color={workbench.market.bars.length ? 'green' : 'default'}>{workbench.market.bars.length ? '缓存日线' : '未覆盖'}</Tag>}
        >
          <StockKlineChart tsCode={workbench.identity.ts_code} />
        </Card>
        <ScoreCard workbench={workbench} />
      </div>

      <div className="workbench-grid-mid">
        <FinancialInsightPanel workbench={workbench} />
        <Card
          className="workbench-detail-card"
          title="风险状态"
          extra={<StatusBadge tone={stateTone(displayValue(workbench.risk.state))}>{displayValue(workbench.risk.state)}</StatusBadge>}
        >
          <Typography.Paragraph className="workbench-qualified-copy">
            {qualifiedRisk ?? '风险核查未覆盖；数据缺失不代表无风险。'}
          </Typography.Paragraph>
          <Descriptions size="small" column={1}>
            <Descriptions.Item label="已验证风险扣分">{displayValue(workbench.scorecard.data?.risk_penalty)}</Descriptions.Item>
            <Descriptions.Item label="软风险核查范围">{softRiskCoverage}</Descriptions.Item>
            <Descriptions.Item label="数据覆盖率">
              {typeof workbench.scorecard.data?.coverage_rate === 'number' ? `${Math.round(workbench.scorecard.data.coverage_rate * 100)}%` : '未覆盖/数据不足'}
            </Descriptions.Item>
          </Descriptions>
          {riskGaps.length ? <><Divider /><GapList gaps={riskGaps} /></> : null}
        </Card>
      </div>

      <div className="workbench-grid-half">
        <Card className="workbench-detail-card" title="风险雷达">
          <OptionalRadarChart data={radar} />
        </Card>
        <PeerComparisonCard workbench={workbench} onOpenEvidence={() => setEvidenceOpen(true)} />
      </div>

      <div className="workbench-grid-half">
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

        <Card
          className="workbench-detail-card"
          title="数据状态与来源审计"
          extra={<Button size="small" onClick={() => setEvidenceOpen(true)}>查看证据</Button>}
        >
          <Descriptions size="small" column={1}>
            <Descriptions.Item label="数据更新">{formatDate(workbench.market.latest_data_at)}</Descriptions.Item>
            <Descriptions.Item label="来源完整度">{provenanceAuditLabel(workbench.provenance.state)}</Descriptions.Item>
            <Descriptions.Item label="本地缓存">{cacheAuditLabel(workbench.market.state)}</Descriptions.Item>
            <Descriptions.Item label="来源核查">{auditSummary}</Descriptions.Item>
          </Descriptions>
          {workbench.provenance.missing_source_ids.length ? (
            <Typography.Paragraph className="workbench-qualified-copy" style={{ marginTop: 10 }}>
              来源快照不完整：{workbench.provenance.missing_source_ids.join('、')}；请在“查看证据”中核对。
            </Typography.Paragraph>
          ) : null}
        </Card>
      </div>

      <EvidenceDrawer
        open={evidenceOpen}
        onClose={() => setEvidenceOpen(false)}
        sources={workbench.sources.items}
        missingSourceIds={workbench.provenance.missing_source_ids}
        sourceStatusByDomain={sourceStatusByDomain}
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
