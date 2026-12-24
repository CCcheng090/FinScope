import { ArrowLeftOutlined, DeleteOutlined, DownloadOutlined, EyeOutlined, FileSearchOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Card, Checkbox, Descriptions, Empty, message, Popconfirm, Space, Table, Tabs, Tag, Timeline, Typography } from 'antd'
import { lazy, Suspense, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { dataAdapter } from '../../app/dataBoundary'
import { markResearchCompletionNotificationRead } from '../../api/notifications'
import { EvidenceDrawer } from '../../components/research/EvidenceDrawer'
import { ClaimLineage } from '../../components/research/ClaimLineage'
import { DebateTheater } from '../../components/research/DebateTheater'
import { AppShell } from '../../components/layout/AppShell'
import { DataState } from '../../components/ui/DataState'
import type { Assessment, FrozenSnapshot, JsonRecord, ResearchRunDetail, ResearchRunListItem, Source } from '../../types/api'
import { formatDate } from './format'
import { buildBriefReportModel, presentBriefText } from './briefReportModel'
import type { HtmlReportOptions } from './htmlReport'
import { normalizeRatingLabel } from './attentionRatingPresentation'

const LazyBriefReportPreviewModal = lazy(() =>
  import('./BriefReportPreviewModal').then((m) => ({ default: m.BriefReportPreviewModal })),
)

type AgentName = 'manager' | 'bull' | 'bear' | 'technical' | 'fundamental' | 'news'

const agentAliases: Record<string, AgentName> = {
  manager: 'manager', llm_synthesizer: 'manager', research_manager: 'manager',
  bull: 'bull', bull_researcher: 'bull',
  bear: 'bear', bear_researcher: 'bear',
  technical: 'technical', technical_analyst: 'technical',
  fundamental: 'fundamental', fundamental_analyst: 'fundamental',
  news: 'news', news_event_analyst: 'news', event_analysis: 'news',
}

const agentMeta: Record<AgentName, { title: string; color: string; empty: string }> = {
  manager: { title: '综合研究主编 · 结论复核', color: 'geekblue', empty: '未保存复核记录。' },
  bull: { title: 'Bull · 正向依据', color: 'red', empty: '未保存正向依据。' },
  bear: { title: 'Bear · 风险反例', color: 'green', empty: '未保存风险反例或失效条件。' },
  technical: { title: '技术 Agent · 可验证结论', color: 'blue', empty: '技术结论未覆盖。' },
  fundamental: { title: '基本面 Agent · 可验证结论', color: 'purple', empty: '基本面结论未覆盖。' },
  news: { title: '新闻 Agent · 可验证结论', color: 'gold', empty: '新闻事件结论未覆盖。' },
}

function asText(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value : null
}

function frozenScoreItems(snapshot: FrozenSnapshot) {
  const scorecard = snapshot.scorecard
  const score = scorecard.score
  const coverage = scorecard.coverage_rate
  const hardRisk = scorecard.hard_risk_triggered
  const items: Array<{ key: string; label: string; children: string }> = []
  if (typeof score === 'number') items.push({ key: 'score', label: '确定性评分', children: score.toFixed(1) })
  if (typeof scorecard.rating === 'string') items.push({ key: 'rating', label: '综合评级', children: normalizeRatingLabel(scorecard.rating) })
  if (typeof coverage === 'number') items.push({ key: 'coverage', label: '数据覆盖率', children: `${Math.round(coverage * 100)}%` })
  if (typeof hardRisk === 'boolean') items.push({ key: 'hard-risk', label: '硬风险核查', children: hardRisk ? '已触发' : '未触发' })
  if (typeof scorecard.risk_penalty === 'number' && scorecard.risk_penalty > 0) {
    items.push({ key: 'risk-penalty', label: '软风险扣分', children: `-${scorecard.risk_penalty}` })
  }
  return items
}

function EvidenceIds({ ids }: { ids: string[] }) {
  return ids.length > 0
    ? <Typography.Text type="secondary" className="numeric">证据 {ids.length} 条</Typography.Text>
    : <Typography.Text type="secondary">未保存证据标识</Typography.Text>
}

function AssessmentGroup({ name, assessments }: { name: AgentName; assessments: Assessment[] }) {
  const meta = agentMeta[name]
  return (
    <section className={`brief-assessment brief-assessment--${name}`} aria-label={meta.title}>
      <div className="brief-assessment__heading"><Tag color={meta.color}>{meta.title}</Tag></div>
      {assessments.length === 0 ? (
        <Typography.Text type="secondary">{meta.empty}</Typography.Text>
      ) : (
        assessments.map((assessment, index) => (
          <article key={`${name}-${index}`} className="brief-assessment__item">
            <Typography.Paragraph className="brief-assessment__summary">{presentBriefText(assessment.summary)}</Typography.Paragraph>
            {assessment.claims.length > 0 ? <ul>{assessment.claims.map((claim) => <li key={claim}>{presentBriefText(claim)}</li>)}</ul> : null}
            {assessment.uncertainties.length > 0 ? (
              <Typography.Paragraph className="brief-assessment__uncertainty">
                待验证项：{assessment.uncertainties.map(presentBriefText).join('；')}
              </Typography.Paragraph>
            ) : null}
            <EvidenceIds ids={assessment.evidence_ids} />
          </article>
        ))
      )}
    </section>
  )
}

function eventTitle(event: JsonRecord) {
  return asText(event.title) ?? asText(event.name) ?? '研究归档节点'
}

function eventDescription(event: JsonRecord) {
  return asText(event.summary) ?? asText(event.description) ?? '研究快照生成节点'
}

function snapshotTimeline(run: ResearchRunDetail, sources: Source[]) {
  const items = [{ color: 'blue', content: <div><strong>{eventTitle(run.brief.event)}</strong><br /><Typography.Text type="secondary">{formatDate(run.brief.generated_at)} · {eventDescription(run.brief.event)}</Typography.Text></div> }]
  return items.concat(sources.filter((source) => source.source_type !== 'market').map((source) => ({ color: 'green', content: <div><strong>{source.title}</strong><br /><Typography.Text type="secondary">{formatDate(source.published_at)} · {source.source_type} · {source.source_id}</Typography.Text></div> })))
}

export function ResearchBrief({ run }: { run: ResearchRunDetail }) {
  const [evidenceOpen, setEvidenceOpen] = useState(false)
  const [timelineExpanded, setTimelineExpanded] = useState(false)
  const model = useMemo(() => buildBriefReportModel(run), [run])
  const snapshot = run.snapshot
  const sources = useMemo(() => (snapshot ? Object.values(snapshot.sources) : []), [snapshot])
  const groups = useMemo(() => {
    const initial: Record<AgentName, Assessment[]> = { manager: [], bull: [], bear: [], technical: [], fundamental: [], news: [] }
    const hasDedicatedNews = run.brief.assessments.some(
      (item) => item.agent_name === 'news_event_analyst' || item.agent_name === 'news',
    )
    const sanitizeManager = model.debateIntegrity.isAdversarial
      && !model.debateIntegrity.allowComparativeExecutive
      && Boolean(model.debateIntegrity.bannerMessage)
    for (const assessment of run.brief.assessments) {
      if (assessment.agent_name === 'event_analysis' && hasDedicatedNews) continue
      const canonicalName = agentAliases[assessment.agent_name]
      if (!canonicalName) continue
      if (canonicalName === 'manager' && sanitizeManager && model.debateIntegrity.bannerMessage) {
        const safeNote = model.debateIntegrity.bannerMessage
        initial.manager.push({
          ...assessment,
          summary: safeNote,
          uncertainties: assessment.uncertainties.map((entry) =>
            entry.startsWith('核心分歧：') ? safeNote : entry,
          ),
        })
      } else {
        initial[canonicalName].push(assessment)
      }
    }
    return initial
  }, [model.debateIntegrity.allowComparativeExecutive, model.debateIntegrity.bannerMessage, model.debateIntegrity.isAdversarial, run.brief.assessments])
  const sourceStatusByDomain = useMemo(() => Object.fromEntries(sources.map((source) => [source.source_type, '归档资料'])), [sources])
  const scoreItems = useMemo(() => {
    const base = snapshot ? frozenScoreItems(snapshot) : []
    const extra = [
      { key: 'saved-evidence-coverage', label: '已保存结论的证据覆盖率', children: `${model.evidenceCompletenessPct}%` },
    ]
    if (model.debateIntegrity.isAdversarial) {
      extra.push({
        key: 'debate-integrity',
        label: '多空辩论完整性',
        children: model.debateIntegrity.statusLabel,
      })
    }
    return [...base, ...extra]
  }, [model.debateIntegrity.isAdversarial, model.debateIntegrity.statusLabel, model.evidenceCompletenessPct, snapshot])
  const hasAdversarialDebate = model.hasAdversarialDebate
  const exec = model.executive

  const summaryTab = (
    <div className="brief-summary-tab">
      <div className="research-brief__grid-2">
        <Card className="brief-stance-card brief-stance-card--bull" title="核心看点与支撑">
          {exec.keyDrivers.length > 0 ? (
            <ul className="brief-bullet-list">
              {exec.keyDrivers.map((item) => <li key={item}>{item}</li>)}
            </ul>
          ) : (
            <Typography.Text type="secondary">暂无突出的正向支撑亮点。</Typography.Text>
          )}
        </Card>
        <Card className="brief-stance-card brief-stance-card--bear" title="主要风险与压制">
          {exec.keyRisks.length > 0 ? (
            <ul className="brief-bullet-list">
              {exec.keyRisks.map((item) => <li key={item}>{item}</li>)}
            </ul>
          ) : (
            <Typography.Text type="secondary">当前覆盖维度未见显著负面压制。</Typography.Text>
          )}
        </Card>
      </div>

      {exec.scenarios.length > 0 || exec.watchChecklist.length > 0 ? (
        <Card title="情景推演与后续跟踪" className="research-brief__row">
          {exec.scenarios.length > 0 ? (
            <div className="brief-scenario-grid">
              {exec.scenarios.map((scenario, idx) => (
                <article key={`${scenario.label}-${idx}`} className="brief-scenario-card">
                  <div className="brief-scenario-card__title">
                    <Tag color="blue">{String.fromCharCode(65 + idx)}</Tag>
                    <Typography.Text strong>{scenario.label}</Typography.Text>
                  </div>
                  <Typography.Paragraph className="brief-scenario-card__line">
                    <Typography.Text type="secondary">触发条件：</Typography.Text>{scenario.condition}
                  </Typography.Paragraph>
                  <Typography.Paragraph className="brief-scenario-card__line">
                    <Typography.Text type="secondary">逻辑推演：</Typography.Text>{scenario.implication}
                  </Typography.Paragraph>
                  <Typography.Text type="secondary" className="brief-scenario-card__metric">
                    关键观察指标：{scenario.watchMetric}
                  </Typography.Text>
                </article>
              ))}
            </div>
          ) : null}
          {exec.watchChecklist.length > 0 ? (
            <div className="brief-watch-block">
              <Typography.Text strong>关键跟踪清单</Typography.Text>
              <ul className="brief-bullet-list">
                {exec.watchChecklist.map((item) => <li key={item}>{item}</li>)}
              </ul>
            </div>
          ) : null}
        </Card>
      ) : null}

      <Card
        title="生成时量化评分快照"
        className="research-brief__row"
        extra={
          snapshot ? (
            <Button
              aria-label="查看证据来源与引用关系"
              icon={<span aria-hidden="true"><FileSearchOutlined /></span>}
              onClick={() => setEvidenceOpen(true)}
            >
              查看证据来源与引用关系
            </Button>
          ) : (
            <Tag color="default">历史归档</Tag>
          )
        }
      >
        {snapshot ? (
          <>
            {scoreItems.length > 0 ? (
              <Descriptions column={4} size="small" items={scoreItems} />
            ) : (
              <Typography.Paragraph type="secondary">生成时的评分快照未记录分项字段。</Typography.Paragraph>
            )}
            {model.evidenceNotes.map(note => (
              <Typography.Paragraph key={note} className="brief-coverage-foot">{note}</Typography.Paragraph>
            ))}
            {model.prioritySources.length > 0 ? (
              <details>
                <summary>公告原文与财务同期对照（{model.prioritySources.length}）</summary>
                {model.prioritySources.map(source => (
                  <article key={source.sourceId}>
                    <Typography.Text strong>{source.title}</Typography.Text>
                    <Typography.Paragraph style={{ whiteSpace: 'pre-line', overflowWrap: 'anywhere' }}>
                      {source.excerpt}
                    </Typography.Paragraph>
                    {source.url ? <a href={source.url} target="_blank" rel="noopener noreferrer">核对原文</a> : null}
                  </article>
                ))}
              </details>
            ) : null}
            {exec.coverageNote ? (
              <Typography.Paragraph type="secondary" className="brief-coverage-foot">
                数据覆盖备注：{exec.coverageNote}
              </Typography.Paragraph>
            ) : null}
            {snapshot.unresolved_source_ids.length > 0 ? (
              <Typography.Paragraph type="warning" style={{ marginTop: 8, marginBottom: 0 }}>
                保存的证据资料不完整：{snapshot.unresolved_source_ids.join('、')}
              </Typography.Paragraph>
            ) : null}
          </>
        ) : (
          <Typography.Paragraph type="warning" style={{ marginBottom: 0 }}>
            归档资料不可用：旧简报未保存评分或证据资料；系统不会用今天的数据回填。
          </Typography.Paragraph>
        )}
      </Card>
    </div>
  )

  const debateTab = (
    <div className="brief-detail-tab">
      {hasAdversarialDebate ? (
        <DebateTheater assessments={run.brief.assessments} verdict={run.brief.debate_verdict} />
      ) : (
        <div className="research-brief__grid-2">
          <Card title="Bull 研究论据"><AssessmentGroup name="bull" assessments={groups.bull} /></Card>
          <Card title="Bear 风险审阅"><AssessmentGroup name="bear" assessments={groups.bear} /></Card>
        </div>
      )}

      <Card
        title="正反论据链路"
        className="research-brief__row"
        extra={<Tag color="blue">{hasAdversarialDebate ? '领域结论 → 独立立论 → 交叉反驳' : '领域结论 → Bull → Bear'}</Tag>}
      >
        <ClaimLineage assessments={run.brief.assessments} />
      </Card>

      <Card title="技术、基本面与新闻分析师结论" className="research-brief__row">
        <div className="research-brief__grid-3">
          <AssessmentGroup name="technical" assessments={groups.technical} />
          <AssessmentGroup name="fundamental" assessments={groups.fundamental} />
          <AssessmentGroup name="news" assessments={groups.news} />
        </div>
      </Card>

      {groups.manager.length > 0 ? (
        <Card title="综合研究主编复核记录" className="research-brief__row">
          <AssessmentGroup name="manager" assessments={groups.manager} />
        </Card>
      ) : null}
    </div>
  )

  const sourcesTab = (
    <div className="brief-sources-tab">
      <Card
        title="公告与新闻时间线"
        extra={
          <Space>
            {snapshot ? (
              <Button
                size="small"
                icon={<span aria-hidden="true"><FileSearchOutlined /></span>}
                onClick={() => setEvidenceOpen(true)}
              >
                打开完整来源抽屉
              </Button>
            ) : null}
            <Button type="link" size="small" onClick={() => setTimelineExpanded((value) => !value)}>
              {timelineExpanded ? '收起' : '展开全部'}
            </Button>
          </Space>
        }
      >
        {snapshot ? (
          <Timeline items={timelineExpanded ? snapshotTimeline(run, sources) : snapshotTimeline(run, sources).slice(0, 6)} />
        ) : (
          <Typography.Paragraph type="warning">归档资料不可用：旧简报未保存证据来源。</Typography.Paragraph>
        )}
      </Card>
    </div>
  )

  return (
    <section className="research-brief" aria-label="结构化研究简报">
      <Card className="research-brief__hero" variant="borderless">
        <div className="research-brief__hero-top">
          <div>
            <Space size={8} wrap>
              <Tag color="green">研究简报</Tag>
              <Tag color={model.debateIntegrity.isAdversarial && !model.debateIntegrity.allowComparativeExecutive ? 'gold' : 'blue'}>
                {exec.verdictTag}
              </Tag>
              {model.debateIntegrity.isAdversarial ? (
                <Tag color={model.debateIntegrity.statusTone === 'positive' ? 'green' : 'gold'}>
                  多空辩论：{model.debateIntegrity.statusLabel}
                </Tag>
              ) : null}
            </Space>
            <Typography.Title level={2}>{run.name} · {run.ts_code}</Typography.Title>
            <Typography.Title level={4} className="research-brief__headline">{exec.headline}</Typography.Title>
            <Typography.Text type="secondary" className="numeric">{formatDate(run.created_at)} · {run.model_name}</Typography.Text>
          </div>
          <Space orientation="vertical" align="end" size={4}>
            {model.scorecard ? (
              <Typography.Text className="research-brief__risk-level numeric">
                关注分 {model.scorecard.scoreText} · {model.scorecard.ratingLabel}
              </Typography.Text>
            ) : null}
            {model.scorecard ? <Typography.Text type="secondary">核心因子覆盖 {model.scorecard.coverageText}</Typography.Text> : null}
            <Typography.Text type="secondary">研究风险：{model.riskShortLabel}</Typography.Text>
          </Space>
        </div>
        {exec.coreThesis.trim() !== exec.headline.trim() ? (
          model.thesisPreview === exec.coreThesis.trim() ? (
            <Typography.Paragraph className="research-brief__summary">{exec.coreThesis}</Typography.Paragraph>
          ) : (
            <>
              {model.thesisPreview && <Typography.Paragraph className="research-brief__summary">{model.thesisPreview}</Typography.Paragraph>}
              <details>
                <summary>展开完整分析</summary>
                <Typography.Paragraph style={{ whiteSpace: 'pre-line' }}>{exec.coreThesis}</Typography.Paragraph>
              </details>
            </>
          )
        ) : null}
        {model.citedFacts.length ? (
          <details>
            <summary>核对关键事实与出处（{model.citedFacts.length}）</summary>
            {model.citedFacts.map(({ claim, sources: references }, index) => (
              <details key={index}>
                <summary>{claim}</summary>
                {references.map(source => (
                  <article key={source.refCode}>
                    <strong>[{source.refCode}] {source.publishedAt} · {source.title}</strong>
                    <Typography.Paragraph style={{ whiteSpace: 'pre-line', overflowWrap: 'anywhere' }}>
                      {source.excerpt || '只保存了标题，正文未覆盖。'}
                    </Typography.Paragraph>
                    {source.url ? <a href={source.url} target="_blank" rel="noopener noreferrer">查看来源</a> : null}
                  </article>
                ))}
              </details>
            ))}
          </details>
        ) : null}
      </Card>

      {model.debateIntegrity.bannerMessage ? (
        <Alert
          type="warning"
          showIcon
          className="research-brief__row"
          title={
            model.debateIntegrity.status === 'unknown'
              ? '历史记录无法确认双边完整性'
              : model.debateIntegrity.debateComplete === true
                ? '部分议题缺少有效双边引用'
                : '双边辩论未完整完成'
          }
          description={model.debateIntegrity.bannerMessage}
        />
      ) : null}

      <Tabs
        className="research-brief__tabs"
        defaultActiveKey="summary"
        items={[
          { key: 'summary', label: '核心研报', children: summaryTab },
          { key: 'debate', label: '多空对抗与分析师', children: debateTab },
          { key: 'sources', label: `证据与时间线（${model.sources.length}）`, children: sourcesTab },
        ]}
      />

      <div className="research-brief__footer-disclaimer">
        <Typography.Text className="research-brief__disclaimer">{model.disclaimer}</Typography.Text>
      </div>

      <EvidenceDrawer
        open={evidenceOpen}
        onClose={() => setEvidenceOpen(false)}
        sources={sources}
        missingSourceIds={snapshot?.unresolved_source_ids ?? []}
        sourceStatusByDomain={sourceStatusByDomain}
      />
    </section>
  )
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
  if (listQuery.isLoading) return <DataState title="正在读取研究归档" detail="加载中…" />
  if (listQuery.isError || !listQuery.data) return <DataState title="研究归档暂时无法加载" detail="请稍后重试。" tone="error" />
  if (listQuery.data.items.length === 0) return <Empty description="尚无已保存研究简报" />
  return (
    <Card className="glass-card--table" title="历史研究简报">
      <Table<ResearchRunListItem>
        rowKey="run_id"
        pagination={false}
        scroll={{ x: 760 }}
        dataSource={listQuery.data.items}
        columns={[
          {
            title: '标的',
            dataIndex: 'name',
            render: (_: string, item) => (
              <Space orientation="vertical" size={0}>
                <Typography.Text strong>{item.name || '名称未保存'}</Typography.Text>
                <Typography.Text code>{item.ts_code}</Typography.Text>
              </Space>
            ),
          },
          { title: '生成时间', dataIndex: 'created_at', render: formatDate },
          { title: '模型', dataIndex: 'model_name' },
          { title: 'Prompt 版本', dataIndex: 'prompt_version' },
          {
            title: '归档资料',
            dataIndex: 'snapshot_state',
            render: (value: string) => {
              const state = archiveStateMeta[value] ?? { label: '归档资料状态未知', color: 'default' }
              return <Tag color={state.color}>{state.label}</Tag>
            },
          },
          {
            title: '操作',
            render: (_, item) => (
              <Space size={4}>
                <Button type="link" onClick={() => onOpen(item.run_id)}>查看研究简报</Button>
                <Popconfirm
                  title="确认删除这条研究简报？"
                  description="删除后无法恢复，仅删除这条历史研究简报。"
                  okText="确认删除简报"
                  cancelText="取消"
                  okButtonProps={{ danger: true, loading: deleteMutation.isPending }}
                  onConfirm={() => deleteMutation.mutate(item.run_id)}
                >
                  <Button type="link" danger aria-label="删除简报" icon={<DeleteOutlined />}>删除简报</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
    </Card>
  )
}

function DirectBrief({ runId, onBack }: { runId: string; onBack: () => void }) {
  const queryClient = useQueryClient()
  const [previewOpen, setPreviewOpen] = useState(false)
  const [downloadingHtml, setDownloadingHtml] = useState(false)
  const [exportOptions, setExportOptions] = useState<Required<Pick<HtmlReportOptions, 'includeDebate' | 'includeSources'>>>({
    includeDebate: false,
    includeSources: false,
  })
  const detailQuery = useQuery({ queryKey: ['research-run', runId], queryFn: ({ signal }) => dataAdapter.getResearchRun(runId, signal), staleTime: Infinity })
  useEffect(() => {
    if (!detailQuery.data) return
    void markResearchCompletionNotificationRead(runId).finally(() => {
      void queryClient.invalidateQueries({ queryKey: ['notifications'] })
      void queryClient.invalidateQueries({ queryKey: ['overview'] })
    })
  }, [detailQuery.data, queryClient, runId])
  if (detailQuery.isLoading) return <DataState title="正在读取研究简报" detail="加载中…" />
  if (detailQuery.isError || !detailQuery.data) return <DataState title="研究简报暂时无法打开" detail="请稍后重试。" tone="error" />
  const run = detailQuery.data
  const handleHtmlDownload = async () => {
    if (downloadingHtml) return
    setDownloadingHtml(true)
    try {
      const { downloadResearchHtml } = await import('./htmlReport')
      downloadResearchHtml(run, exportOptions)
      const edition = exportOptions.includeDebate && exportOptions.includeSources
        ? '完整版（含辩论与溯源）'
        : exportOptions.includeDebate
          ? '含辩论过程版'
          : exportOptions.includeSources
            ? '含证据溯源版'
            : '精简阅读版'
      void message.success(`已开始下载 HTML 研报（${edition}）`)
    } catch (error) {
      void message.error(error instanceof Error ? error.message : 'HTML 研报导出失败，请稍后重试')
    } finally {
      setDownloadingHtml(false)
    }
  }
  return (
    <>
      <div className="research-brief__toolbar-row">
        <Space wrap className="research-brief__toolbar">
          <Button icon={<ArrowLeftOutlined />} onClick={onBack}>返回历史简报</Button>
          <Button icon={<EyeOutlined />} onClick={() => setPreviewOpen(true)}>研报预览</Button>
          <Button
            type="primary"
            icon={<DownloadOutlined />}
            loading={downloadingHtml}
            onClick={() => { void handleHtmlDownload() }}
          >
            导出 HTML 研报
          </Button>
        </Space>
        <Space wrap size={14} className="research-brief__export-options">
          <Typography.Text type="secondary" style={{ fontSize: 12.5 }}>导出补充项：</Typography.Text>
          <Checkbox
            checked={exportOptions.includeDebate}
            onChange={(event) => setExportOptions((prev) => ({ ...prev, includeDebate: event.target.checked }))}
          >
            附带辩论过程
          </Checkbox>
          <Checkbox
            checked={exportOptions.includeSources}
            onChange={(event) => setExportOptions((prev) => ({ ...prev, includeSources: event.target.checked }))}
          >
            附带溯源证据
          </Checkbox>
        </Space>
      </div>
      <ResearchBrief run={run} />
      {previewOpen ? (
        <Suspense fallback={null}>
          <LazyBriefReportPreviewModal
            open={previewOpen}
            run={run}
            options={exportOptions}
            onOptionsChange={setExportOptions}
            onClose={() => setPreviewOpen(false)}
            onDownloadHtml={() => { void handleHtmlDownload() }}
          />
        </Suspense>
      ) : null}
    </>
  )
}

export function ArchivePage() {
  const { briefId } = useParams()
  const navigate = useNavigate()
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)
  const activeRunId = briefId ?? selectedRunId
  return (
    <AppShell title={activeRunId ? '结构化研究简报' : '研究简报'}>
      {activeRunId ? (
        <DirectBrief runId={activeRunId} onBack={() => { setSelectedRunId(null); navigate('/briefs') }} />
      ) : (
        <ArchiveIndex onOpen={(runId) => { setSelectedRunId(runId); navigate(`/briefs/${encodeURIComponent(runId)}`) }} />
      )}
    </AppShell>
  )
}
