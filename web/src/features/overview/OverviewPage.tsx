import type { CSSProperties } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Col, Row, Space, Statistic, Table, Tag, Typography, message } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { Link } from 'react-router-dom'
import { recomputeCacheScores, resumeCsi300Refresh, runCacheScan, startCsi300Refresh, stopCsi300Refresh } from '../../api/actions'
import { getLatestCsi300Refresh } from '../../api/operations'
import { getOverview } from '../../api/overview'
import { AppShell } from '../../components/layout/AppShell'
import { DataState } from '../../components/ui/DataState'
import { StatusBadge, type StatusTone } from '../../components/ui/StatusBadge'
import type { Csi300RefreshRun, OverviewCandidate, ScheduledScan } from '../../types/api'
import { presentCandidateGap } from './candidatePresentation'
import { attentionRatingPresentation } from '../research/attentionRatingPresentation'
import { PriorityCandidateCarousel } from './PriorityCandidateCarousel'

function formatDate(value: string | null | undefined) {
  if (!value) return '暂无时间记录'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false })
}

function percent(value: number) {
  return `${Math.round(value * 100)}%`
}

function scanTone(scan: ScheduledScan | null): StatusTone {
  if (!scan) return 'uncovered'
  if (scan.status === 'success' || scan.status === 'completed') return 'positive'
  if (scan.status === 'failed') return 'risk'
  return 'watch'
}

function scanLabel(scan: ScheduledScan | null) {
  if (!scan) return '尚无扫描记录'
  if (scan.status === 'success' || scan.status === 'completed') return '最近任务成功'
  if (scan.status === 'failed') return '最近任务失败'
  return '最近任务跳过或进行中'
}

function isCsi300RefreshActive(run: Csi300RefreshRun | null | undefined) {
  return run?.status === 'queued' || run?.status === 'running'
}

function csi300RefreshTone(run: Csi300RefreshRun | null | undefined): StatusTone {
  if (!run) return 'uncovered'
  if (run.status === 'completed') return 'positive'
  if (run.status === 'failed') return 'risk'
  if (run.status === 'partial' || run.status === 'stopped') return 'watch'
  return 'info'
}

function csi300RefreshLabel(run: Csi300RefreshRun | null | undefined) {
  if (!run) return '尚无全量刷新任务'
  return ({ queued: '等待执行', running: '正在刷新', stopped: '已停止，可继续未完成项目', partial: '部分完成，可继续未完成项目', completed: '已完成', failed: '任务失败，可继续未完成项目' } as const)[run.status]
}

function csi300CompletedCount(run: Csi300RefreshRun) {
  return run.succeeded_count + run.partial_count + run.failed_count + run.skipped_count
}

function Csi300RefreshPanel({
  run,
  loading,
  queryError,
  onStart,
  onResume,
  onStop,
}: {
  run: Csi300RefreshRun | null | undefined
  loading: boolean
  queryError: boolean
  onStart: () => void
  onResume: (runId: string) => void
  onStop: (runId: string) => void
}) {
  const active = isCsi300RefreshActive(run)
  const canResume = run?.status === 'stopped' || run?.status === 'partial' || run?.status === 'failed'
  return <section className="content-panel" aria-label="沪深 300 数据刷新任务">
    <div className="panel-heading">
      <div><p className="eyebrow">CSI 300 DATA REFRESH</p><h2>沪深 300 真实数据刷新</h2></div>
      <Space wrap>
        {canResume && run ? <Button loading={loading} onClick={() => onResume(run.run_id)}>继续未完成项目</Button> : null}
        {active && run ? <Button danger loading={loading} onClick={() => onStop(run.run_id)}>停止任务</Button> : null}
        <Button type="primary" loading={loading} disabled={active} onClick={onStart}>刷新沪深 300 数据</Button>
      </Space>
    </div>
    <div className="panel-body">
      <p className="qualified-copy">仅在你点击按钮后访问真实数据 Provider；任务不调用 LLM。页面刷新和导航仅读取任务状态。</p>
      {queryError ? <p className="muted">任务状态暂时无法读取；未自动创建刷新任务。</p> : run ? <dl className="task-grid">
        <div><dt>处理进度</dt><dd>{csi300CompletedCount(run)}/{run.total_count}</dd></div>
        <div><dt>成功 / 部分 / 失败 / 跳过</dt><dd>{run.succeeded_count} / {run.partial_count} / {run.failed_count} / {run.skipped_count}</dd></div>
        <div><dt>任务状态</dt><dd><StatusBadge tone={csi300RefreshTone(run)}>{csi300RefreshLabel(run)}</StatusBadge></dd></div>
        <div><dt>最近更新</dt><dd>{formatDate(run.updated_at)}</dd></div>
        {run.error_code ? <div><dt>错误原因</dt><dd>{run.error_code}</dd></div> : null}
      </dl> : <p className="muted">尚无全量刷新任务。创建任务前不会请求行情、财务、估值、事件或风险数据。</p>}
    </div>
  </section>
}

function CandidateTable({ candidates }: { candidates: OverviewCandidate[] }) {
  if (candidates.length === 0) {
    return <DataState title="当前没有可展示的真实缓存候选" detail="尚未发现已启用自选股对应的本地评分卡；系统没有插入演示数据。" />
  }

  const ratings = [...new Set(candidates.map((candidate) => candidate.rating))]
  const columns: ColumnsType<OverviewCandidate> = [
    { title: '股票', key: 'stock', width: 180, render: (_, candidate) => <Link className="candidate-link" to={`/watchlist/${encodeURIComponent(candidate.ts_code)}`}><strong>{candidate.name}</strong><code>{candidate.ts_code}</code></Link> },
    { title: '关注评级', dataIndex: 'rating', key: 'rating', filters: ratings.map((value) => ({ text: value, value })), onFilter: (value, candidate) => candidate.rating === value, render: (rating) => {
      const presentation = attentionRatingPresentation(rating, undefined)
      return <span className="candidate-rating" style={{ '--candidate-rating-color': presentation.color } as CSSProperties}>{presentation.label}</span>
    } },
    { title: '分数', dataIndex: 'score', key: 'score', sorter: (a, b) => a.score - b.score, defaultSortOrder: 'descend', render: (value) => <span className="numeric">{value.toFixed(0)}</span> },
    { title: '覆盖率', dataIndex: 'coverage_rate', key: 'coverage', sorter: (a, b) => a.coverage_rate - b.coverage_rate, render: (value) => <span className="numeric">{percent(value)}</span> },
    { title: '风险状态', key: 'risk', render: (_, candidate) => <><StatusBadge tone={candidate.risk_status.tone}>{candidate.risk_status.label}</StatusBadge><small className="risk-qualified">{candidate.risk_status.qualified_wording}</small></> },
    { title: '变化原因', dataIndex: 'reason', key: 'reason', width: 260, render: (reason) => presentCandidateGap(reason) },
    { title: '数据时间与缺口', key: 'gaps', width: 250, render: (_, candidate) => <><time dateTime={candidate.as_of}>{formatDate(candidate.as_of)}</time>{candidate.data_gaps.length > 0 ? candidate.data_gaps.map((gap) => <span className="gap" key={gap}>{presentCandidateGap(gap)}</span>) : <span className="gap">未报告数据缺口</span>}</> },
  ]
  return <Table<OverviewCandidate> aria-label="候选股票表" rowKey="ts_code" columns={columns} dataSource={candidates} pagination={false} size="middle" scroll={{ x: 1120 }} />
}

function OverviewContent() {
  const queryClient = useQueryClient()
  const query = useQuery({ queryKey: ['overview'], queryFn: ({ signal }) => getOverview(signal), staleTime: 30_000 })
  const csi300RefreshQuery = useQuery({
    queryKey: ['csi300-refresh', 'latest'],
    queryFn: ({ signal }) => getLatestCsi300Refresh(signal),
    staleTime: 0,
    refetchInterval: (refreshQuery) => isCsi300RefreshActive(refreshQuery.state.data?.latest_csi300_refresh) ? 5_000 : false,
    refetchIntervalInBackground: false,
  })
  const [messageApi, messageContext] = message.useMessage()
  const scanMutation = useMutation({
    mutationFn: runCacheScan,
    onSuccess: async (outcome) => {
      if (['success', 'succeeded', 'completed'].includes(outcome.status)) {
        messageApi.success('缓存扫描请求已完成，请查看本次任务状态。')
        await Promise.all([queryClient.invalidateQueries({ queryKey: ['overview'] }), queryClient.invalidateQueries({ queryKey: ['latest-scan'] }), queryClient.invalidateQueries({ queryKey: ['health'] })])
      } else messageApi.warning(`扫描未完成（${outcome.error_code ?? outcome.status}）；原有缓存未被伪造或替换。`)
    },
    onError: () => messageApi.error('扫描请求失败；本地缓存和研究归档未被修改。'),
  })
  const recomputeMutation = useMutation({
    mutationFn: recomputeCacheScores,
    onSuccess: async (outcome) => {
      if (['success', 'succeeded', 'completed'].includes(outcome.status)) {
        messageApi.success('已按当前 SQLite 缓存重新计算评分；未访问外部数据、未调用 LLM、未重复发送通知。')
        await queryClient.invalidateQueries({ queryKey: ['overview'] })
      } else messageApi.warning(`重新计算未完成（${outcome.error_code ?? outcome.status}）；原评分卡未被伪造或替换。`)
    },
    onError: () => messageApi.error('重新计算请求失败；原评分卡与缓存未被修改。'),
  })
  const refreshMutation = useMutation({
    mutationFn: startCsi300Refresh,
    onSuccess: async (outcome) => {
      if (outcome.status !== 'queued') {
        messageApi.warning(`全量刷新任务未创建（${outcome.error_code ?? outcome.status}）；未伪造或替换本地缓存。`)
        return
      }
      messageApi.success('沪深 300 全量刷新任务已创建；将按任务状态更新进度。')
      await csi300RefreshQuery.refetch()
    },
    onError: () => messageApi.error('全量刷新任务创建失败；未伪造或替换本地缓存。'),
  })
  const resumeMutation = useMutation({
    mutationFn: resumeCsi300Refresh,
    onSuccess: async (outcome) => {
      if (outcome.status !== 'queued') {
        messageApi.warning(`继续任务未被接受（${outcome.error_code ?? outcome.status}）；已保存的数据缓存未被修改。`)
        return
      }
      messageApi.success('已请求继续未完成项目；不会自动重试已失败或已部分完成的终态项目。')
      await csi300RefreshQuery.refetch()
    },
    onError: () => messageApi.error('继续任务请求失败；已保存的数据缓存未被修改。'),
  })
  const stopMutation = useMutation({
    mutationFn: stopCsi300Refresh,
    onSuccess: async (outcome) => {
      if (outcome.status !== 'stopped') {
        messageApi.warning(`停止任务未被接受（${outcome.error_code ?? outcome.status}）；已保存的数据缓存未被修改。`)
        return
      }
      messageApi.info('已请求停止沪深 300 刷新任务；已完成项目会保留在缓存中。')
      await csi300RefreshQuery.refetch()
    },
    onError: () => messageApi.error('停止任务请求失败；已保存的数据缓存未被修改。'),
  })
  if (query.isLoading) return <DataState title="正在读取本地缓存概览" detail="该请求仅读取已保存的 SQLite 数据。" />
  if (query.isError || !query.data) return <DataState title="概览暂时无法加载" detail="未修改缓存或研究归档；请稍后重试。" tone="error" />

  const overview = query.data
  const scan = overview.latest_scheduled_scan
  const candidates = overview.candidates
  const ratingChanged = candidates.filter((candidate) => /变化|调整|上调|下调/.test(candidate.reason)).length
  const hardRiskCount = candidates.filter((candidate) => candidate.hard_risk_triggered).length
  const stronglyWatchCount = candidates.filter((candidate) => candidate.rating === '强烈关注').length
  return (
    <>
      {messageContext}
      <section className="overview-alert" aria-label="扫描说明"><Typography.Text>自动扫描范围：<span>{overview.scan_scope}</span>；候选评分来自已保存的确定性评分卡，扫描过程不调用 LLM。</Typography.Text><Space wrap><Tag color="blue">沪深 300：<span>{overview.csi300_scan.status}</span></Tag><Button loading={recomputeMutation.isPending} onClick={() => recomputeMutation.mutate()}>根据当前缓存重新计算</Button><Button type="primary" loading={scanMutation.isPending} onClick={() => scanMutation.mutate()}>运行确定性扫描</Button></Space></section>
      <Csi300RefreshPanel
        run={csi300RefreshQuery.data?.latest_csi300_refresh}
        loading={refreshMutation.isPending || resumeMutation.isPending || stopMutation.isPending}
        queryError={csi300RefreshQuery.isError}
        onStart={() => refreshMutation.mutate()}
        onResume={(runId) => resumeMutation.mutate(runId)}
        onStop={(runId) => stopMutation.mutate(runId)}
      />
      <Row gutter={[14, 14]} className="overview-metrics" id="scan-status" aria-label="候选统计">
        <Col xs={24} sm={12} xl={6}><Card className="metric-card"><Statistic title="新增候选" value={candidates.length} styles={{ content: { color: '#159b67' } }} /><Typography.Text type="secondary">当前返回的缓存候选，不等同于历史新增。</Typography.Text></Card></Col>
        <Col xs={24} sm={12} xl={6}><Card className="metric-card"><Statistic title="强烈关注" value={stronglyWatchCount} styles={{ content: { color: '#355cf5' } }} /><Typography.Text type="secondary">仅按后端评级字段统计。</Typography.Text></Card></Col>
        <Col xs={24} sm={12} xl={6}><Card className="metric-card"><Statistic title="评级发生变化" value={ratingChanged} styles={{ content: { color: '#d99016' } }} /><Typography.Text type="secondary">仅识别后端原因中明确的变化描述。</Typography.Text></Card></Col>
        <Col xs={24} sm={12} xl={6}><Card className="metric-card"><Statistic title="硬风险熔断" value={hardRiskCount} styles={{ content: { color: '#df4b62' } }} /><Typography.Text type="secondary">仅统计已验证的硬风险触发。</Typography.Text></Card></Col>
      </Row>
      {overview.csi300_candidates.length > 0 ? (
        <PriorityCandidateCarousel candidates={overview.csi300_candidates} csi300Status={overview.csi300_scan.status} scope="csi300" />
      ) : overview.csi300_scan.member_count > 0 ? (
        <section className="content-panel" aria-label="沪深 300 候选状态">
          <DataState
            title={overview.csi300_scan.status.includes('不可用')
              ? '沪深 300 来源暂不可用，已保留上次目录与缓存状态'
              : '沪深 300 已接入，但当前真实缓存中暂无符合条件的优先研究候选'}
            detail={`缓存覆盖 ${overview.csi300_scan.cached_count}/${overview.csi300_scan.member_count}；缺失不代表低分或无风险`}
          />
        </section>
      ) : null}
      <section className="content-panel" id="candidate-table" aria-labelledby="candidate-title">
        <div className="panel-heading"><div><p className="eyebrow">CACHE CANDIDATES</p><h2 id="candidate-title">候选股票</h2></div><p>评分、评级、覆盖率和风险状态均由后端返回；可按评级、分数、覆盖率筛选排序。</p></div>
        <CandidateTable candidates={candidates} />
      </section>
      <section className="content-panel task-summary" id="task-summary" aria-labelledby="task-title">
        <div className="panel-heading"><div><p className="eyebrow">TASK LEDGER</p><h2 id="task-title">最近一次扫描任务</h2></div><StatusBadge tone={scanTone(scan)}>{scanLabel(scan)}</StatusBadge></div>
        {scan ? <dl className="task-grid"><div><dt>完成时间</dt><dd>{formatDate(scan.completed_at)}</dd></div><div><dt>处理范围</dt><dd>{scan.scanned_count ?? 0} 只缓存自选股</dd></div><div><dt>候选数量</dt><dd>{scan.candidate_count ?? 0}</dd></div><div><dt>结果原因</dt><dd>{scan.reason_code ?? '未记录异常原因'}</dd></div></dl> : <p className="muted">尚无任务台账。该状态不代表未检查到风险或没有数据问题。</p>}
      </section>
    </>
  )
}

export function OverviewPage() {
  return <AppShell title="今日候选"><OverviewContent /></AppShell>
}
