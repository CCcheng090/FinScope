import { useState, type CSSProperties } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Col, Descriptions, Divider, Modal, Row, Space, Tag, Typography, message } from 'antd'
import { useParams } from 'react-router-dom'
import { generateResearch, refreshStock } from '../../api/actions'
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

function ScoreCard({ workbench }: { workbench: Workbench }) {
  const data = workbench.scorecard.data
  const score = asNumber(data?.score)
  const coverage = asNumber(data?.coverage_rate)
  const ratingPresentation = attentionRatingPresentation(data?.rating, score)
  const factors = data?.factor_scores
  const factorEntries = factors && typeof factors === 'object' && !Array.isArray(factors)
    ? Object.entries(factors as JsonRecord).filter(([, value]) => asNumber(value) !== undefined)
    : []
  const countedFactors = factorEntries.map(([name]) => factorLabels[name] ?? name).join('、') || '暂无'
  const missingFactors = factors && typeof factors === 'object' && !Array.isArray(factors)
    ? Object.entries(factors as JsonRecord).filter(([, value]) => asNumber(value) === undefined).map(([name]) => factorLabels[name] ?? name).join('、') || '无'
    : '未保存'
  return <Card className="workbench-score-card" style={{ '--rating-color': ratingPresentation.color } as CSSProperties} title="关注评分" extra={<Tag className="workbench-score-card__rating">{ratingPresentation.label}</Tag>}>
    <Row align="middle" gutter={[20, 16]} className="workbench-score-card__summary">
      <Col flex="1 1 170px"><div className="workbench-score-card__score" style={{ '--rating-color': ratingPresentation.color } as CSSProperties}><span className="workbench-score-card__score-value">{score === undefined ? '—' : score.toLocaleString('zh-CN', { maximumFractionDigits: Number.isInteger(score) ? 0 : 1 })}</span><span className="workbench-score-card__score-caption">确定性关注评分</span></div></Col>
      <Col flex="0 1 220px"><AttentionRatingGauge rating={data?.rating} score={score} /></Col>
      <Col flex="1 1 190px"><Descriptions size="small" column={1} className="workbench-score-card__details">
        <Descriptions.Item label="评分模式">{data?.style === 'balanced' ? '均衡' : displayValue(data?.style)}</Descriptions.Item>
        <Descriptions.Item label="数据覆盖率">{coverage === undefined ? '未覆盖/数据不足' : `${Math.round(coverage * 100)}%`}</Descriptions.Item>
        <Descriptions.Item label="评分状态">{workbench.scorecard.state === 'available' ? '评分卡已生成' : presentState(workbench.scorecard.state)}</Descriptions.Item>
        {data?.hard_risk_triggered !== undefined ? <Descriptions.Item label="硬风险熔断">{displayValue(data.hard_risk_triggered)}</Descriptions.Item> : null}
      </Descriptions></Col>
    </Row>
    {factorEntries.length > 0 ? <><Divider /><div className="workbench-factor-list" aria-label="评分分项贡献">{factorEntries.map(([name, value]) => <div key={name}><span>{factorLabels[name] ?? name}</span><strong>{displayValue(value)}</strong></div>)}</div></> : null}
    <Typography.Paragraph className="workbench-qualified-copy">当前已计入：{countedFactors}；暂未计入：{missingFactors}。</Typography.Paragraph>
    {workbench.scorecard.gaps?.length ? <><Divider /><GapList gaps={workbench.scorecard.gaps} /></> : null}
  </Card>
}

function metric(value: unknown, suffix = '') { return typeof value === 'number' && Number.isFinite(value) ? `${value.toLocaleString('zh-CN', { maximumFractionDigits: 2 })}${suffix}` : '—' }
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
  const pe = asNumber(valuation?.pe_dynamic ?? valuation?.pe_ttm), staticPe = asNumber(valuation?.pe_static), pb = asNumber(valuation?.pb_mrq ?? valuation?.pb), psMrq = asNumber(valuation?.ps_mrq), psTtm = asNumber(valuation?.ps_ttm), peRank = asNumber(valuation?.industry_pe_percentile), pbRank = asNumber(valuation?.industry_pb_percentile)
  const valuationSummary = `P/E(动) ${displayValuationMultiple(pe, { summary: true })}，P/E(静) ${displayValuationMultiple(staticPe, { summary: true })}，市净率(MRQ) ${displayValuationMultiple(pb, { summary: true })}，市销率(MRQ) ${displayValuationMultiple(psMrq, { summary: true })}，市销率(TTM) ${displayValuationMultiple(psTtm, { summary: true })}。${peRank !== undefined || pbRank !== undefined ? `同行分位：PE ${peRank === undefined ? '当前暂无可靠数据' : `${Math.round(peRank * 100)}%`}，PB ${pbRank === undefined ? '当前暂无可靠数据' : `${Math.round(pbRank * 100)}%`}。` : '暂未获得足够的同行数据，本次不将估值纳入评分。'}`
  const profitSummary = roe !== undefined || margin !== undefined || gross !== undefined || revenue !== undefined || profit !== undefined ? `ROE ${metric(roe, '%')}，净利率 ${metric(margin, '%')}，毛利率 ${metric(gross, '%')}，营收同比 ${metric(revenue, '%')}，归母净利润同比 ${metric(profit, '%')}。` : '缺少最近报告期的盈利指标，暂不做盈利能力判断。'
  const healthSummary = debt !== undefined || current !== undefined || quick !== undefined || cashRatio !== undefined ? `资产负债率 ${metric(debt, '%')}，流动比率 ${metric(current)}，速动比率 ${metric(quick)}，现金比率 ${metric(cashRatio)}。` : '缺少最近报告期的财务健康指标，暂不做判断。'
  const valuationItems = [['P/E(动)', pe], ['P/E(静)', staticPe], ['市净率(MRQ)', pb], ['市销率(MRQ)', psMrq], ['市销率(TTM)', psTtm]] as const
  const profitabilityItems = [['ROE(TTM)', roe], ['净利率', margin], ['毛利率', gross], ['营收同比', revenue], ['归母净利润同比', profit]] as const
  const healthItems = [['负债/资产', debt], ['流动比率', current], ['速动比率', quick], ['现金比率', cashRatio]] as const
  const cards = [
    ['估值', displayState(workbench.valuation.state, valuationItems.map(([, value]) => value)), valuationSummary, valuationItems.map(([label, value]) => [label, displayValuationMultiple(value)])],
    ['盈利能力', displayState(workbench.financial.state, profitabilityItems.map(([, value]) => value)), profitSummary, profitabilityItems.map(([label, value]) => [label, metric(value, label === 'ROE(TTM)' || label === '净利率' || label === '毛利率' || label === '营收同比' || label === '归母净利润同比' ? '%' : '')])],
    ['财务健康', displayState(workbench.financial.state, healthItems.map(([, value]) => value)), healthSummary, healthItems.map(([label, value]) => [label, metric(value, label === '负债/资产' ? '%' : '')])],
  ] as const
  return <Card className="workbench-detail-card" title="基本面分析"><Row gutter={[12, 12]}>{cards.map(([title, state, summary, items]) => <Col xs={24} xl={8} key={title}><Card size="small" className="workbench-detail-card" title={title} extra={<StatusBadge tone={stateTone(state)}>{presentState(state)}</StatusBadge>}><Typography.Paragraph className="workbench-qualified-copy">{summary}</Typography.Paragraph><div className="workbench-factor-list">{items.map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div></Card></Col>)}</Row></Card>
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
    return <Card className="workbench-detail-card" title="同业比较" extra={<Tag>数据不足</Tag>}><DataState title="同业比较数据不足" detail="尚未保存同一行业、同一估值快照和可审计证据的完整比较数据；不会使用估算补充。" /></Card>
  }

  const peerMetric = (label: string, value: number | undefined, percentile: number | undefined, peers: number | undefined) => <div className="peer-comparison-card__metric" key={label}>
    <div className="peer-comparison-card__metric-heading"><Typography.Text type="secondary">{label}</Typography.Text><Tag color={percentile === undefined ? 'default' : percentile < 0.25 ? 'green' : percentile > 0.75 ? 'orange' : 'blue'}>{peerRangeLabel(percentile)}</Tag></div>
    <Typography.Text className="peer-comparison-card__multiple">{displayValuationMultiple(value)}</Typography.Text>
    <div className="peer-comparison-card__percentile">{percentile === undefined ? '分位暂不适用' : `行业分位 ${Math.round(percentile * 100)}%`}</div>
    <Typography.Text type="secondary">{peers === undefined ? '有效样本未保存' : `${label.startsWith('PE') ? 'PE' : 'PB'} 有效样本 ${peers} 家`}</Typography.Text>
  </div>

  return <Card className="workbench-detail-card peer-comparison-card" title="同业比较" extra={<Tag color="green">已验证数据</Tag>}>
    <div className="peer-comparison-card__header"><div><Typography.Text strong>同行估值分位</Typography.Text><Typography.Paragraph type="secondary">行业：{industryName}</Typography.Paragraph></div><Button size="small" onClick={onOpenEvidence}>查看估值证据</Button></div>
    <div className="peer-comparison-card__metrics">{peerMetric('PE(TTM)', pe, pePercentile, pePeers)}{peerMetric('PB', pb, pbPercentile, pbPeers)}</div>
    <Typography.Paragraph className="peer-comparison-card__note">分位用于描述该股票在同一行业有效样本中的相对位置，不构成买卖建议。数据日期：{formatDate(typeof valuation?.as_of === 'string' ? valuation.as_of : undefined)}；来源：{peerSourceLabel(valuation?.valuation_method)}。</Typography.Paragraph>
  </Card>
}

function ActionControls({ tsCode }: { tsCode: string }) {
  const queryClient = useQueryClient()
  const [messageApi, contextHolder] = message.useMessage()
  const refresh = useMutation({
    mutationFn: () => refreshStock(tsCode),
    onSuccess: async (outcome) => {
      if (['success', 'succeeded', 'completed'].includes(outcome.status)) {
        messageApi.success('刷新请求已完成，正在读取新的本地缓存。')
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ['workbench', tsCode] }),
          queryClient.invalidateQueries({ queryKey: ['daily-bars', tsCode] }),
        ])
      } else messageApi.warning(`刷新未完成（${outcome.error_code ?? outcome.status}）；保留原有缓存。`)
    },
    onError: () => messageApi.error('刷新请求失败；原有缓存未被替换。'),
  })
  const research = useMutation({
    mutationFn: () => generateResearch(tsCode),
    onSuccess: async (outcome) => {
      if (['success', 'succeeded', 'completed'].includes(outcome.status)) {
        messageApi.success('研究简报任务已完成，可在研究简报中查看历史记录。')
        await queryClient.invalidateQueries({ queryKey: ['research-runs'] })
      } else messageApi.warning(`研究简报未完成（${outcome.error_code ?? outcome.status}）；原有归档未被替换。`)
    },
    onError: () => messageApi.error('生成研究简报失败；评分卡和缓存数据未被修改。'),
  })
  const confirmResearch = () => {
    Modal.confirm({
      title: '生成深度研究简报？',
      content: '该操作会显式调用已配置的大模型。模型只能解释后端来源事实，不能修改评分、评级或硬风险状态。',
      okText: '确认生成',
      cancelText: '取消',
      onOk: () => research.mutateAsync(),
    })
  }
  return <>{contextHolder}<Space wrap className="workbench-action-controls"><Button onClick={() => refresh.mutate()} loading={refresh.isPending}>强制刷新数据</Button><Button type="primary" onClick={confirmResearch} loading={research.isPending}>生成深度研究简报</Button></Space></>
}

function WorkbenchContent({ workbench }: { workbench: Workbench }) {
  const [evidenceOpen, setEvidenceOpen] = useState(false)
  const [eventsExpanded, setEventsExpanded] = useState(false)
  const riskGaps = asTextList(workbench.risk.gaps)
  const qualifiedRisk = typeof workbench.risk.qualified_status === 'string' ? workbench.risk.qualified_status : null
  const softRiskCoverage = formatSoftRiskCoverage(workbench.risk.soft_risk_coverage)
  const radar = workbench.risk.radar
  const sourceStatusByDomain = Object.fromEntries(workbench.source_statuses.items.flatMap((item) => typeof item.domain === 'string' && typeof item.availability === 'string' ? [[item.domain, item.availability]] : []))
  const sourceById = Object.fromEntries(workbench.sources.items.map((source) => [source.source_id, source]))
  const auditSummary = sourceAuditSummary(workbench.source_statuses.items)
  return <>
    <section className="workbench-hero" aria-label="当前股票研究工作台">
      <div><Space size={10} align="baseline"><Typography.Title level={2}>{workbench.identity.name}</Typography.Title><Typography.Text strong>{workbench.identity.ts_code}</Typography.Text></Space><Typography.Paragraph type="secondary">最新缓存数据：{formatDate(workbench.market.latest_data_at)} · 页面进入不会刷新 Provider 或调用 LLM</Typography.Paragraph></div>
      <ActionControls tsCode={workbench.identity.ts_code} />
    </section>

    <Row gutter={[16, 16]}>
      <Col xs={24} xl={15}><Card className="workbench-market-card" title="价格与成交量" extra={<Tag color={workbench.market.bars.length ? 'green' : 'default'}>{workbench.market.bars.length ? '缓存日线' : '未覆盖'}</Tag>}><StockKlineChart tsCode={workbench.identity.ts_code} /></Card></Col>
      <Col xs={24} xl={9}><ScoreCard workbench={workbench} /></Col>
    </Row>

    <Row gutter={[16, 16]} className="workbench-row">
      <Col xs={24} lg={16}><FinancialInsightPanel workbench={workbench} /></Col>
      <Col xs={24} lg={8}><Card className="workbench-detail-card" title="风险状态" extra={<StatusBadge tone={stateTone(displayValue(workbench.risk.state))}>{displayValue(workbench.risk.state)}</StatusBadge>}><Typography.Paragraph className="workbench-qualified-copy">{qualifiedRisk ?? '风险核查未覆盖；数据缺失不代表无风险。'}</Typography.Paragraph><Descriptions size="small" column={1}><Descriptions.Item label="已验证风险扣分">{displayValue(workbench.scorecard.data?.risk_penalty)}</Descriptions.Item><Descriptions.Item label="软风险核查范围">{softRiskCoverage}</Descriptions.Item><Descriptions.Item label="数据覆盖率">{typeof workbench.scorecard.data?.coverage_rate === 'number' ? `${Math.round(workbench.scorecard.data.coverage_rate * 100)}%` : '未覆盖/数据不足'}</Descriptions.Item></Descriptions>{riskGaps.length ? <><Divider /><GapList gaps={riskGaps} /></> : null}</Card></Col>
    </Row>

    <Row gutter={[16, 16]} className="workbench-row">
      <Col xs={24} lg={12}><Card className="workbench-detail-card" title="风险雷达" extra={<Tag>五个可审计维度</Tag>}><OptionalRadarChart data={radar} /></Card></Col>
      <Col xs={24} lg={12}><PeerComparisonCard workbench={workbench} onOpenEvidence={() => setEvidenceOpen(true)} /></Col>
    </Row>

    <Row gutter={[16, 16]} className="workbench-row">
      <Col xs={24} lg={12}><Card className="workbench-detail-card" title="公告与新闻时间线" extra={<StatusBadge tone={stateTone(workbench.verified_events.state)}>{workbench.verified_events.items.length ? `已保存 ${workbench.verified_events.items.length} 条来源记录` : presentState(workbench.verified_events.state)}</StatusBadge>}>{workbench.verified_events.items.length ? <><div className="workbench-event-list">{(eventsExpanded ? workbench.verified_events.items : workbench.verified_events.items.slice(0, 3)).map((event, index) => { const sourceId = typeof event.source_id === 'string' ? event.source_id : ''; const source = sourceById[sourceId]; const summary = typeof event.summary === 'string' && event.summary.trim() ? event.summary : source?.excerpt; return <div key={`${sourceId}-${index}`}><Typography.Text strong>{displayValue(event.title)}</Typography.Text><Typography.Paragraph>{summary?.trim() || '该来源未提供可展示摘要。'}</Typography.Paragraph><Space><Typography.Text type="secondary">{formatDate(typeof event.occurred_at === 'string' ? event.occurred_at : undefined)}</Typography.Text>{source?.url ? <a href={source.url} target="_blank" rel="noreferrer">查看原文</a> : <Typography.Text type="secondary">原文链接未提供</Typography.Text>}</Space></div> })}</div>{workbench.verified_events.items.length > 3 ? <Button type="link" onClick={() => setEventsExpanded((value) => !value)}>{eventsExpanded ? '收起时间线' : `展开全部 ${workbench.verified_events.items.length} 条`}</Button> : null}</> : <Typography.Text type="secondary">未保存已验证公告或新闻；这不代表不存在事件风险。</Typography.Text>}</Card></Col>
      <Col xs={24} lg={12}><Card className="workbench-detail-card" title="数据状态与来源审计" extra={<Button size="small" onClick={() => setEvidenceOpen(true)}>查看证据</Button>}><Descriptions size="small" column={1}><Descriptions.Item label="数据更新">{formatDate(workbench.market.latest_data_at)}</Descriptions.Item><Descriptions.Item label="来源完整度">{provenanceAuditLabel(workbench.provenance.state)}</Descriptions.Item><Descriptions.Item label="本地缓存">{cacheAuditLabel(workbench.market.state)}</Descriptions.Item><Descriptions.Item label="来源核查">{auditSummary}</Descriptions.Item></Descriptions>{workbench.provenance.missing_source_ids.length ? <Typography.Paragraph className="workbench-qualified-copy">来源快照不完整：{workbench.provenance.missing_source_ids.join('、')}；请在“查看证据”中核对。</Typography.Paragraph> : null}</Card></Col>
    </Row>
    <EvidenceDrawer open={evidenceOpen} onClose={() => setEvidenceOpen(false)} sources={workbench.sources.items} missingSourceIds={workbench.provenance.missing_source_ids} sourceStatusByDomain={sourceStatusByDomain} />
  </>
}

export function WorkbenchPage() {
  const { tsCode } = useParams()
  const query = useQuery({ queryKey: ['workbench', tsCode], queryFn: ({ signal }) => dataAdapter.getWorkbench(tsCode!, signal), enabled: Boolean(tsCode), staleTime: 30_000 })
  return <AppShell title="研究工作台">{!tsCode ? <DataState title="请选择一只已缓存自选股" detail="工作台仅展示 SQLite 中已保存的缓存数据；当前页面未发起 Provider 或 LLM 请求。" /> : query.isLoading ? <DataState title="正在读取单股本地缓存" detail="页面加载只发送只读请求。" /> : query.isError || !query.data ? <DataState title="工作台暂时无法加载" detail="未修改评分卡、缓存或研究归档；请稍后重试。" tone="error" /> : <WorkbenchErrorBoundary><WorkbenchContent workbench={query.data} /></WorkbenchErrorBoundary>}</AppShell>
}
