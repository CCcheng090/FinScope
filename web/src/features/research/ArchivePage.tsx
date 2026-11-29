import { ArrowLeftOutlined, DeleteOutlined, DownloadOutlined, FileSearchOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Col, Descriptions, Empty, message, Popconfirm, Row, Space, Table, Tag, Timeline, Typography } from 'antd'
import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { dataAdapter } from '../../app/dataBoundary'
import { markResearchCompletionNotificationRead } from '../../api/notifications'
import { EvidenceDrawer } from '../../components/research/EvidenceDrawer'
import { ClaimLineage } from '../../components/research/ClaimLineage'
import { AppShell } from '../../components/layout/AppShell'
import { DataState } from '../../components/ui/DataState'
import type { Assessment, FrozenSnapshot, JsonRecord, ResearchRunDetail, ResearchRunListItem, Source } from '../../types/api'
import { formatDate } from './format'
import { frozenRunMarkdown, safeFrozenFilename } from './frozenMarkdown'
import { downloadResearchPdf } from './pdfExport'
import { briefStatusPresentation } from './briefStatusPresentation'

type AgentName = 'manager' | 'bull' | 'bear' | 'technical' | 'fundamental' | 'news'

const agentAliases: Record<string, AgentName> = {
  manager: 'manager', llm_synthesizer: 'manager',
  bull: 'bull', bull_researcher: 'bull',
  bear: 'bear', bear_researcher: 'bear',
  technical: 'technical', technical_analyst: 'technical',
  fundamental: 'fundamental', fundamental_analyst: 'fundamental',
  news: 'news', news_event_analyst: 'news', event_analysis: 'news',
}

const agentMeta: Record<AgentName, { title: string; color: string; empty: string }> = {
  manager: { title: 'Manager · 分歧与待验证项', color: 'geekblue', empty: '未保存 Manager 的分歧或待验证项。' },
  bull: { title: 'Bull · 正向依据', color: 'green', empty: '未保存 Bull 的正向依据。' },
  bear: { title: 'Bear · 风险与反例', color: 'red', empty: '未保存 Bear 的风险反例或失效条件。' },
  technical: { title: '技术 Agent · 可验证结论', color: 'blue', empty: '技术结论未覆盖。' },
  fundamental: { title: '基本面 Agent · 可验证结论', color: 'purple', empty: '基本面结论未覆盖。' },
  news: { title: '新闻 Agent · 可验证结论', color: 'gold', empty: '新闻事件结论未覆盖。' },
}

function downloadFrozenMarkdown(run: ResearchRunDetail) {
  const blob = new Blob([frozenRunMarkdown(run)], { type: 'text/markdown;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = safeFrozenFilename(run)
  anchor.click()
  URL.revokeObjectURL(url)
}

function asText(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value : null
}

function presentBriefText(value: string): string {
  return value
    .replace(/评级为\s*(watch|avoid|moderate|strong)/gi, (_all, rating: string) => `评级为${({ watch: '观望', avoid: '谨慎规避', moderate: '适度关注', strong: '强烈关注' }[rating.toLowerCase()] ?? rating)}`)
    .replace(/stage=research_manager; reason_code=structured_output_invalid; attempts=2/g, '综合 Agent 连续两次未通过结构化校验。')
    .replace(/final_reason_code=schema_invalid/g, '最终失败原因：返回字段不符合格式。')
    .replace(/final_reason_code=json_invalid/g, '最终失败原因：返回内容不是有效 JSON。')
    .replace(/final_reason_code=source_reference_invalid/g, '最终失败原因：来源引用不符合要求。')
    .replace(/final_reason_code=claim_reference_invalid/g, '最终失败原因：前序结论引用不符合要求。')
    .replace(/final_reason_code=narrative_invalid/g, '最终失败原因：结论内容触发安全限制。')
    .replace(/final_reason_code=structured_contract_invalid/g, '最终失败原因：返回内容未满足结构化契约。')
}

function frozenScoreItems(snapshot: FrozenSnapshot) {
  const scorecard = snapshot.scorecard
  const score = scorecard.score
  const coverage = scorecard.coverage_rate
  const hardRisk = scorecard.hard_risk_triggered
  const items: Array<{ key: string; label: string; children: string }> = []
  if (typeof score === 'number') items.push({ key: 'score', label: '确定性评分', children: score.toFixed(1) })
  if (typeof scorecard.rating === 'string') items.push({ key: 'rating', label: '关注评级', children: scorecard.rating })
  if (typeof coverage === 'number') items.push({ key: 'coverage', label: '数据覆盖率', children: `${Math.round(coverage * 100)}%` })
  if (typeof hardRisk === 'boolean') items.push({ key: 'hard-risk', label: '硬风险熔断', children: hardRisk ? '已触发' : '未触发（仅代表生成时核查范围）' })
  if (typeof scorecard.risk_penalty === 'number') items.push({ key: 'risk-penalty', label: '风险扣分', children: String(scorecard.risk_penalty) })
  return items
}

function EvidenceIds({ ids }: { ids: string[] }) {
  return ids.length > 0 ? <Typography.Text type="secondary">已关联 {ids.length} 条证据，可在证据审计中查看来源。</Typography.Text> : <Typography.Text type="secondary">未保存证据标识</Typography.Text>
}

function AssessmentGroup({ name, assessments }: { name: AgentName; assessments: Assessment[] }) {
  const meta = agentMeta[name]
  return <section className={`brief-assessment brief-assessment--${name}`} aria-label={meta.title}>
    <div className="brief-assessment__heading"><Tag color={meta.color}>{meta.title}</Tag></div>
    {assessments.length === 0 ? <Typography.Text type="secondary">{meta.empty}</Typography.Text> : assessments.map((assessment, index) => <article key={`${name}-${index}`} className="brief-assessment__item">
      <Typography.Paragraph className="brief-assessment__summary">{presentBriefText(assessment.summary)}</Typography.Paragraph>
      {assessment.claims.length > 0 ? <ul>{assessment.claims.map((claim) => <li key={claim}>{presentBriefText(claim)}</li>)}</ul> : null}
      {assessment.uncertainties.length > 0 ? <Typography.Paragraph className="brief-assessment__uncertainty">待验证 / 失效条件：{assessment.uncertainties.map(presentBriefText).join('；')}</Typography.Paragraph> : null}
      <EvidenceIds ids={assessment.evidence_ids} />
    </article>)}</section>
}

function eventTitle(event: JsonRecord) {
  return asText(event.title) ?? asText(event.name) ?? '已保存研究事件'
}

function eventDescription(event: JsonRecord) {
  return asText(event.summary) ?? asText(event.description) ?? '事件详情未随研究简报归档保存。'
}

function snapshotTimeline(run: ResearchRunDetail, sources: Source[]) {
  const items = [{ color: 'blue', content: <div><strong>{eventTitle(run.brief.event)}</strong><br /><Typography.Text type="secondary">{formatDate(run.brief.generated_at)} · {eventDescription(run.brief.event)}</Typography.Text></div> }]
  return items.concat(sources.filter((source) => source.source_type !== 'market').map((source) => ({ color: 'green', content: <div><strong>{source.title}</strong><br /><Typography.Text type="secondary">{formatDate(source.published_at)} · {source.source_type} · {source.source_id}</Typography.Text></div> })))
}

export function ResearchBrief({ run }: { run: ResearchRunDetail }) {
  const [evidenceOpen, setEvidenceOpen] = useState(false)
  const [timelineExpanded, setTimelineExpanded] = useState(false)
  const snapshot = run.snapshot
  const sources = useMemo(() => snapshot ? Object.values(snapshot.sources) : [], [snapshot])
  const groups = useMemo(() => {
    const initial: Record<AgentName, Assessment[]> = { manager: [], bull: [], bear: [], technical: [], fundamental: [], news: [] }
    for (const assessment of run.brief.assessments) {
      const canonicalName = agentAliases[assessment.agent_name]
      if (canonicalName) initial[canonicalName].push(assessment)
    }
    return initial
  }, [run.brief.assessments])
  const sourceStatusByDomain = useMemo(() => Object.fromEntries(sources.map((source) => [source.source_type, '归档资料（原始状态未保存）'])), [sources])
  const scoreItems = snapshot ? frozenScoreItems(snapshot) : []
  const status = useMemo(() => briefStatusPresentation(run.brief.risk_level, run.brief.evidence_completeness, groups.manager), [groups.manager, run.brief.evidence_completeness, run.brief.risk_level])

  return <section className="research-brief" aria-label="结构化研究简报">
    <Card className="research-brief__hero" variant="borderless">
      <div className="research-brief__hero-top">
        <div><Tag color="blue">结构化研究简报</Tag><Typography.Title level={2}>{run.name} · {run.ts_code}</Typography.Title><Typography.Text>{formatDate(run.created_at)} · {run.model_name} · {run.prompt_version}</Typography.Text></div>
        <Space orientation="vertical" align="end" size={4}><Typography.Text className="research-brief__risk-level">{status.riskLabel}</Typography.Text><Typography.Text>{status.evidenceLabel}</Typography.Text><Tag color={status.managerTone === 'warning' ? 'gold' : status.managerTone === 'success' ? 'green' : 'default'}>{status.managerLabel}</Tag></Space>
      </div>
      <Typography.Paragraph className="research-brief__summary">{presentBriefText(run.brief.final_summary)}</Typography.Paragraph>
      {status.managerTone === 'warning' ? <Typography.Paragraph type="warning">前序领域与正反结论已保存，但最终综合结论未通过结构化校验；请查看各 Agent 结论与证据链路，不将本段视为完整研究结论。</Typography.Paragraph> : null}
      <Typography.Text className="research-brief__disclaimer">{run.brief.disclaimer}</Typography.Text>
    </Card>

    <Row gutter={[16, 16]} className="research-brief__row">
      <Col xs={24} xl={15}>
        <Card title="研究结论与待验证事项" extra={<Tag color="geekblue">生成时保存的资料</Tag>}>
          <AssessmentGroup name="manager" assessments={groups.manager} />
        </Card>
      </Col>
      <Col xs={24} xl={9}>
        <Card title="公告与新闻时间线" extra={<Space size={8}><Tag>生成时保存的证据</Tag><Button type="link" size="small" onClick={() => setTimelineExpanded((value) => !value)}>{timelineExpanded ? '收起' : '展开全部'}</Button></Space>}>
          <Typography.Text type="secondary">展示生成当时保存的评分与证据</Typography.Text><Typography.Text type="secondary">，不使用今天的数据回填。</Typography.Text>
          {snapshot ? <>{!timelineExpanded && snapshotTimeline(run, sources).length > 3 ? <Typography.Paragraph type="secondary">默认展示前 3 条，共 {snapshotTimeline(run, sources).length} 条已保存事件。</Typography.Paragraph> : null}<Timeline items={(timelineExpanded ? snapshotTimeline(run, sources) : snapshotTimeline(run, sources).slice(0, 3))} /></> : <Typography.Paragraph type="warning">归档资料不可用：旧简报未保存证据来源；不能以当前新闻或公告回填。</Typography.Paragraph>}
        </Card>
      </Col>
    </Row>

    <Row gutter={[16, 16]} className="research-brief__row">
      <Col xs={24} lg={12}><Card title="Bull 研究论据"><AssessmentGroup name="bull" assessments={groups.bull} /></Card></Col>
      <Col xs={24} lg={12}><Card title="Bear 风险审阅"><AssessmentGroup name="bear" assessments={groups.bear} /></Card></Col>
    </Row>

    <Card title="正反论据链路" className="research-brief__row" extra={<Tag color="blue">领域结论 → Bull → Bear</Tag>}>
      <ClaimLineage assessments={run.brief.assessments} />
    </Card>

    <Card title="技术、基本面与新闻的可验证结论" className="research-brief__row">
      <Row gutter={[20, 20]}><Col xs={24} lg={8}><AssessmentGroup name="technical" assessments={groups.technical} /></Col><Col xs={24} lg={8}><AssessmentGroup name="fundamental" assessments={groups.fundamental} /></Col><Col xs={24} lg={8}><AssessmentGroup name="news" assessments={groups.news} /></Col></Row>
    </Card>

    <Card title="生成时保存的评分与证据" className="research-brief__row" extra={snapshot ? <Button aria-label="查看证据来源与引用关系" icon={<span aria-hidden="true"><FileSearchOutlined /></span>} onClick={() => setEvidenceOpen(true)}>查看证据来源与引用关系</Button> : <Tag color="default">归档资料不可用</Tag>}>
      {snapshot ? <>
        {scoreItems.length > 0 ? <Descriptions column={{ xs: 1, sm: 2, lg: 4 }} size="small" items={scoreItems} /> : <Typography.Paragraph type="warning">生成时的评分资料未保存可展示字段；系统不会以今天的评分、评级、覆盖率或风险状态回填。</Typography.Paragraph>}
        {snapshot.data_gaps.length > 0 ? <Typography.Paragraph className="research-brief__gaps">生成时的数据缺口：{snapshot.data_gaps.join('；')}</Typography.Paragraph> : null}
        {snapshot.unresolved_source_ids.length > 0 ? <Typography.Paragraph type="warning"><span>保存的证据资料不完整：{snapshot.unresolved_source_ids.join('、')}</span><span>。缺失不代表来源不存在或风险不存在。</span></Typography.Paragraph> : null}
      </> : <Typography.Paragraph type="warning">归档资料不可用：旧简报未保存评分或证据资料；系统不会用今天的数据回填。</Typography.Paragraph>}
    </Card>

    <EvidenceDrawer open={evidenceOpen} onClose={() => setEvidenceOpen(false)} sources={sources} missingSourceIds={snapshot?.unresolved_source_ids ?? []} sourceStatusByDomain={sourceStatusByDomain} />
  </section>
}

const archiveStateMeta: Record<string, { label: string; color: string }> = {
  valid: { label: '归档资料完整', color: 'green' },
  legacy_missing: { label: '旧简报缺少归档资料', color: 'gold' },
  invalid: { label: '归档资料无法读取', color: 'red' },
}

function ArchiveIndex({ onOpen }: { onOpen: (id: string) => void }) {
  const queryClient = useQueryClient()
  const listQuery = useQuery({ queryKey: ['research-runs'], queryFn: ({ signal }) => dataAdapter.getResearchRuns(signal), staleTime: 30_000 })
  const deleteMutation = useMutation({
    mutationFn: (runId: string) => dataAdapter.deleteResearchRun(runId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['research-runs'] })
      void message.success('研究简报已删除')
    },
    onError: () => { void message.error('删除简报失败，请稍后重试') },
  })
  if (listQuery.isLoading) return <DataState title="正在读取本地研究归档" detail="归档列表仅来自 SQLite；不会重新请求数据源或模型。" />
  if (listQuery.isError || !listQuery.data) return <DataState title="研究归档暂时无法加载" detail="未修改历史研究简报或生成时保存的资料；请稍后重试。" tone="error" />
  if (listQuery.data.items.length === 0) return <Empty description="尚无已保存研究简报；不会以示例数据替代。" />
  return <Card title="历史研究简报" extra="打开简报只读取生成当时保存的评分与证据">
    <Table<ResearchRunListItem> rowKey="run_id" pagination={false} scroll={{ x: 760 }} dataSource={listQuery.data.items} columns={[
      { title: '股票', dataIndex: 'name', render: (_: string, item) => <Space orientation="vertical" size={0}><Typography.Text strong>{item.name || '名称未保存'}</Typography.Text><Typography.Text code>{item.ts_code}</Typography.Text></Space> },
      { title: '生成时间', dataIndex: 'created_at', render: formatDate },
      { title: '模型', dataIndex: 'model_name' },
      { title: 'Prompt 版本', dataIndex: 'prompt_version' },
      { title: '归档资料', dataIndex: 'snapshot_state', render: (value: string) => { const state = archiveStateMeta[value] ?? { label: '归档资料状态未知', color: 'default' }; return <Tag color={state.color}>{state.label}</Tag> } },
      { title: '操作', render: (_, item) => <Space size={4}><Button type="link" onClick={() => onOpen(item.run_id)}>查看研究简报</Button><Popconfirm title="确认删除这条研究简报？" description="删除后无法恢复，仅删除这条历史研究简报。" okText="确认删除简报" cancelText="取消" okButtonProps={{ danger: true, loading: deleteMutation.isPending }} onConfirm={() => deleteMutation.mutate(item.run_id)}><Button type="link" danger aria-label="删除简报" icon={<DeleteOutlined />}>删除简报</Button></Popconfirm></Space> },
    ]} />
  </Card>
}

function DirectBrief({ runId, onBack }: { runId: string; onBack: () => void }) {
  const queryClient = useQueryClient()
  const detailQuery = useQuery({ queryKey: ['research-run', runId], queryFn: ({ signal }) => dataAdapter.getResearchRun(runId, signal), staleTime: Infinity })
  useEffect(() => {
    if (!detailQuery.data) return
    void markResearchCompletionNotificationRead(runId).finally(() => {
      void queryClient.invalidateQueries({ queryKey: ['notifications'] })
      void queryClient.invalidateQueries({ queryKey: ['overview'] })
    })
  }, [detailQuery.data, queryClient, runId])
  if (detailQuery.isLoading) return <DataState title="正在读取研究简报" detail="不会回填今天的行情、新闻或评分。" />
  if (detailQuery.isError || !detailQuery.data) return <DataState title="研究简报暂时无法打开" detail="原有归档未被修改；请稍后重试。" tone="error" />
  const handlePdfDownload = () => {
    try {
      downloadResearchPdf(detailQuery.data)
      void message.success('PDF 已开始下载')
    } catch (error) {
      void message.error(error instanceof Error ? error.message : 'PDF 导出失败，请稍后重试')
    }
  }
  return <><Space className="research-brief__toolbar"><Button icon={<ArrowLeftOutlined />} onClick={onBack}>返回历史简报</Button><Button icon={<DownloadOutlined />} onClick={handlePdfDownload}>导出 PDF</Button><Button type="primary" icon={<DownloadOutlined />} onClick={() => downloadFrozenMarkdown(detailQuery.data)}>导出 Markdown</Button></Space><ResearchBrief run={detailQuery.data} /></>
}

export function ArchivePage() {
  const { briefId } = useParams()
  const navigate = useNavigate()
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)
  const activeRunId = briefId ?? selectedRunId
  return <AppShell title={activeRunId ? '结构化研究简报' : '研究简报'}>{activeRunId ? <DirectBrief runId={activeRunId} onBack={() => { setSelectedRunId(null); navigate('/briefs') }} /> : <ArchiveIndex onOpen={(runId) => { setSelectedRunId(runId); navigate(`/briefs/${encodeURIComponent(runId)}`) }} />}</AppShell>
}
