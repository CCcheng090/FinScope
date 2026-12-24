import { describe, expect, it, vi } from 'vitest'

import type { ResearchRunDetail } from '../../types/api'
import { buildBriefReportModel, safeReportFilename } from './briefReportModel'
import { downloadResearchHtml, renderResearchHtmlDocument, type HtmlDownloadEnvironment } from './htmlReport'

const richRun: ResearchRunDetail = {
  run_id: 'run-rich-2026',
  ts_code: '600519.SH',
  name: '贵州茅台',
  scorecard_id: 'sc-2026-1',
  model_name: 'deepseek-reasoner',
  prompt_version: 'debate-v3-r2@secret-prompt-tag',
  created_at: '2026-12-18T16:30:00',
  snapshot_state: 'valid',
  brief: {
    final_summary: '评级为 strong_bull，基本面现金流稳健且技术面呈多头排列，短期关注批价与旺季动销验证。',
    risk_level: 'medium',
    evidence_completeness: 0.86,
    action: 'review',
    generated_at: '2026-12-18T16:30:00',
    disclaimer: '本简报仅供研究参考，不构成任何投资建议或交易指引。',
    event: { title: '主动发起深度研究', summary: '多空 2 轮对抗辩论' },
    executive_brief: {
      headline: '现金流与高分红筑底，旺季批价是下一阶段核心风向标',
      verdict_tag: '基本面稳健 · 观察批价',
      core_thesis: '公司盈利质量与现金流仍居行业前列，近一期营收同比 +12.5%、ROE 保持 30% 以上，叠加未来三年 75% 分红底线形成估值锚。\n当前核心分歧集中在高端酒渠道批价节奏与终端动销弹性，技术面均线偏多但仍需业绩窗口验证。',
      key_drivers: [
        '近一期财报营收同比 +12.5%，ROE 维持 30% 以上，现金流充沛',
        '未来三年现金分红率不低于 75%，股息回报提供较强防御底线',
        '技术面 26 项指标 18 项偏多，20 日均额保持 48.5 亿元高流动性',
      ],
      key_risks: [
        '宏观消费复苏斜率偏缓可能压制高端白酒批价弹性',
        '若单季增速换挡，高分红难以完全对冲估值中枢波动',
      ],
      scenarios: [
        {
          label: '旺季动销回暖',
          condition: '连续 4 周飞天批价企稳回升且季报合同负债环比增加',
          implication: '盈利增速预期稳固，估值中枢具备向上修复基础。',
          watch_metric: '飞天批价周度走势与季报合同负债',
        },
        {
          label: '渠道去库延续',
          condition: '批价持续走弱且单季营收增速回落至个位数',
          implication: '市场将转向防御定价，短期股价波动加大。',
          watch_metric: '渠道库存周转与单季营收同比',
        },
      ],
      watch_checklist: [
        '跟踪春节前飞天批价与核心经销商回款进度',
        '复核下一期定期报告的合同负债与经营现金流净额',
      ],
      coverage_note: '暂缺低波回撤因子与股权质押明细',
    },
    debate_verdict: {
      rounds_completed: 2,
      stopped_reason: 'converged',
      consensus_points: ['现金流与毛利率维持行业高位'],
      issues: [
        {
          topic: '渠道批价承压是否会传导至表观业绩',
          bull_claim_ids: ['bull_r1_1'],
          bear_claim_ids: ['bear_r1_1'],
          evidence_assessment: '合同负债提供一定缓冲，但短期动销仍待旺季验证。',
          verdict: 'balanced',
          resolution_condition: '连续 4 周飞天批价企稳且季报预收款环比增长',
        },
      ],
      key_watch_triggers: ['观察春节旺季批价与库存周转天数'],
    },
    assessments: [
      {
        agent_name: 'technical_analyst',
        stance: 'fact',
        summary: '均线多头排列，量价配合健康。',
        claims: ['MA5 高于 MA20 且成交额高于 20 日均线'],
        claim_evidence: [
          {
            claim_id: 'tech_1',
            claim: 'MA5 高于 MA20 且 20 日成交额维持 48.5 亿元以上',
            evidence_ids: ['src-mkt-1'],
          },
        ],
        evidence_ids: ['src-mkt-1'],
        uncertainties: [],
        confidence: 0.82,
      },
      {
        agent_name: 'fundamental_analyst',
        stance: 'fact',
        summary: '盈利能力稳定，现金流充沛。',
        claims: ['ROE 维持高位'],
        claim_evidence: [
          {
            claim_id: 'fund_1',
            claim: '近一期财报营收同比 +12.5%，ROE 保持 30% 以上',
            evidence_ids: ['src-fin-1'],
          },
        ],
        evidence_ids: ['src-fin-1'],
        uncertainties: ['渠道库存口径未覆盖'],
        confidence: 0.88,
      },
      {
        agent_name: 'news_event_analyst',
        stance: 'fact',
        summary: '近期发布分红规划公告，无重大负面监管处罚。',
        claims: ['公告承诺未来三年分红率不低于 75%'],
        evidence_ids: ['src-ann-1'],
        uncertainties: [],
        confidence: 0.8,
      },
      {
        agent_name: 'bull_researcher',
        stance: 'positive',
        debate_round: 1,
        debate_stage: 'opening',
        summary: '高分红底线与技术面共振支撑估值修复。',
        claims: ['高分红与稳健现金流提供估值安全垫'],
        claim_evidence: [
          {
            claim_id: 'bull_r1_1',
            relation: 'open',
            claim: '高分红规划与 30%+ ROE 形成较强防御属性',
            evidence_ids: ['src-fin-1', 'src-ann-1'],
            invalidation_condition: '单季营收增速跌破 5%',
          },
        ],
        evidence_ids: ['src-fin-1', 'src-ann-1'],
        uncertainties: [],
        confidence: 0.74,
      },
      {
        agent_name: 'bear_researcher',
        stance: 'caution',
        debate_round: 1,
        debate_stage: 'opening',
        summary: '若宏观消费恢复不及预期，批价回落将压制估值弹性。',
        claims: ['批价波动与估值中枢下移风险'],
        claim_evidence: [
          {
            claim_id: 'bear_r1_1',
            relation: 'open',
            claim: '历史高分红难以完全对冲增速换挡期的估值压缩',
            evidence_ids: ['src-fin-1'],
            invalidation_condition: '批价企稳反弹超 5%',
          },
        ],
        evidence_ids: ['src-fin-1'],
        uncertainties: ['经销商库存数据未覆盖'],
        confidence: 0.71,
      },
      {
        agent_name: 'bull_researcher',
        stance: 'positive',
        debate_round: 2,
        debate_stage: 'rebuttal',
        summary: '回应批价担忧：合同负债与分红底线提供缓冲。',
        claims: ['合同负债支撑短期业绩平滑'],
        claim_evidence: [
          {
            claim_id: 'bull_r2_1',
            relation: 'defend',
            target_claim_ids: ['bear_r1_1'],
            claim: '高分红底线叠加预收款缓冲，估值下行空间相对可控',
            evidence_ids: ['src-fin-1', 'src-ann-1'],
            invalidation_condition: '合同负债连续两季大幅下滑',
          },
        ],
        evidence_ids: ['src-fin-1', 'src-ann-1'],
        uncertainties: [],
        confidence: 0.73,
      },
      {
        agent_name: 'bear_researcher',
        stance: 'caution',
        debate_round: 2,
        debate_stage: 'rebuttal',
        summary: '交叉反驳多头防御逻辑：终端批价仍是核心变量。',
        claims: ['终端批价若持续回落仍会压制估值'],
        claim_evidence: [
          {
            claim_id: 'bear_r2_1',
            relation: 'rebut',
            target_claim_ids: ['bull_r1_1'],
            claim: '分红底线不能替代终端动销与批价企稳',
            evidence_ids: ['src-fin-1'],
            invalidation_condition: '连续 4 周批价企稳回升',
          },
        ],
        evidence_ids: ['src-fin-1'],
        uncertainties: ['经销商库存数据未覆盖'],
        confidence: 0.72,
      },
      {
        agent_name: 'research_manager',
        stance: 'audit',
        summary: '多空证据各具支撑，建议持续跟踪旺季动销与批价数据。',
        claims: ['结合分项评分与批价高频信号复核'],
        evidence_ids: ['src-mkt-1', 'src-fin-1', 'src-ann-1'],
        uncertainties: ['批价第三方数据未覆盖'],
        confidence: 0.79,
      },
    ],
  },
  snapshot: {
    version: '1',
    scorecard_id: 'sc-2026-1',
    scorecard: {
      ts_code: '600519.SH',
      as_of: '2026-12-18T15:00:00',
      style: 'balanced',
      policy_version: 'attention-v4-balanced',
      industry_kind: 'non_financial',
      score: 76.5,
      base_score: 78.5,
      risk_penalty: 2,
      rating: 'strong_bull',
      coverage_rate: 0.85,
      hard_risk_triggered: false,
      hard_risk_flags: [],
      factor_scores: {
        technical: 82,
        fundamental: 86,
        valuation: 61,
        liquidity_position: 74,
        risk_lowvol: null,
      },
      factor_statuses: {
        technical: 'available',
        fundamental: 'available',
        valuation: 'available',
        liquidity_position: 'available',
        risk_lowvol: 'not_covered',
      },
      factor_details: {
        technical: {
          weight: 40,
          contribution: 32.8,
          osc_bull: 5,
          osc_neutral: 5,
          osc_bear: 1,
          osc_rating: 'bull',
          ma_bull: 13,
          ma_neutral: 1,
          ma_bear: 1,
          ma_rating: 'strong_bull',
          tv_bull: 18,
          tv_neutral: 6,
          tv_bear: 2,
          tv_total: 26,
          tv_rating: 'strong_bull',
        },
      },
      data_gaps: ['低波回撤因子未覆盖'],
      risk_not_covered: ['股权质押明细'],
    },
    sources: {
      'src-mkt-1': {
        source_id: 'src-mkt-1',
        source_type: 'market',
        title: '日线行情与成交额快照',
        published_at: '2026-12-18T15:00:00',
        excerpt: '收盘 1520.00 元，20 日均额 48.5 亿元',
      },
      'src-fin-1': {
        source_id: 'src-fin-1',
        source_type: 'financial',
        title: '最新季报核心财务摘要',
        published_at: '2026-10-30T08:00:00',
        excerpt: '营收同比 +12.5%，ROE 31.2%',
        url: 'https://www.cninfo.com.cn/new/disclosure/detail?stockCode=600519',
      },
      'src-ann-1': {
        source_id: 'src-ann-1',
        source_type: 'announcement',
        title: '关于 2026–2028 年度现金分红回报规划的公告',
        published_at: '2026-11-15T18:00:00',
        excerpt: '每年度分配的现金红利总额不低于当年归母净利润的 75%',
        url: 'javascript:alert(1)',
      },
    },
    resolved_source_ids: ['src-mkt-1', 'src-fin-1', 'src-ann-1'],
    unresolved_source_ids: ['src-missing-9'],
    data_gaps: ['批价第三方高频源未覆盖'],
  },
}

describe('briefReportModel & interactive htmlReport v2', () => {
  it('renders a concise reader-first HTML report by default without debate logs, source table, or repetitive boilerplate', () => {
    const model = buildBriefReportModel(richRun)
    expect(model.executive.fromStructured).toBe(true)
    expect(model.scorecard?.ratingLabel).toBe('强烈看多')
    expect(model.scorecard?.hardRiskLabel).toBe('未触发')
    expect(model.scorecard?.factors.find((item) => item.key === 'risk_lowvol')?.scoreText).toBe('未覆盖')
    expect(model.sources.find((item) => item.sourceId === 'src-fin-1')?.url).toMatch(/^https:\/\//)
    expect(model.sources.find((item) => item.sourceId === 'src-ann-1')?.url).toBeNull()

    const html = renderResearchHtmlDocument(richRun)

    // Clean reader-first executive sections
    expect(html).toContain('贵州茅台')
    expect(html).toContain('600519.SH')
    expect(html).toContain('现金流与高分红筑底，旺季批价是下一阶段核心风向标')
    expect(html).toContain('基本面稳健 · 观察批价')
    expect(html).toContain('核心看点 vs 主要风险')
    expect(html).toContain('情景推演与跟踪清单')
    expect(html).toContain('旺季动销回暖')
    expect(html).toContain('后续跟踪清单（可点击勾选）')
    expect(html).toContain('技术指标多空投票分布')
    expect(html).toContain('看多 18')
    expect(html).toContain('未覆盖')
    expect(html).toContain('暂缺低波回撤因子与股权质押明细')
    expect(html).toContain('本简报仅供研究参考，不构成任何投资建议或交易指引。')

    // Default concise edition omits debate panel and source table
    expect(html).not.toContain('data-tab-panel="debate"')
    expect(html).not.toContain('data-tab-panel="sources"')
    expect(html).not.toContain('仅代表生成时核查范围')
    expect(html).not.toContain('缺失不代表来源不存在或风险不存在')

    // Zero raw dumps, slugs, or prompt leaks
    expect(html).not.toContain('[object Object]')
    expect(html).not.toContain('600519\\.SH')
    expect(html).not.toContain('strong_bull')
    expect(html).not.toContain('bull_researcher')
    expect(html).not.toContain('technical_analyst')
    expect(html).not.toContain('debate-v3-r2@secret-prompt-tag')
  })

  it('includes interactive debate and searchable source tabs only when requested', () => {
    const model = buildBriefReportModel(richRun)
    const finRef = model.sources.find((item) => item.sourceId === 'src-fin-1')?.refCode
    expect(finRef).toBeTruthy()

    const fullHtml = renderResearchHtmlDocument(richRun, {
      includeDebate: true,
      includeSources: true,
    })

    expect(fullHtml).toContain('data-tab-panel="debate"')
    expect(fullHtml).toContain('data-tab-panel="sources"')
    expect(fullHtml).toContain('裁判分议题裁决')
    expect(fullHtml).toContain('第 1 轮 · 独立立论')
    expect(fullHtml).toContain('交叉反驳')
    expect(fullHtml).toContain('可溯源证据库')
    expect(fullHtml).toContain('data-source-search="true"')
    expect(fullHtml).toContain(`data-jump-source="${finRef}"`)
    expect(fullHtml).toContain('https://www.cninfo.com.cn/new/disclosure/detail?stockCode=600519')
    expect(fullHtml).not.toContain('javascript:alert(1)')
    expect(fullHtml).toContain('src-missing-9')
  })

  it('gracefully derives readable summary for legacy archives without executive_brief or degraded manager output', () => {
    const degradedLegacy: ResearchRunDetail = {
      ...richRun,
      brief: {
        ...richRun.brief,
        executive_brief: null,
        final_summary: '证据不足，建议人工复核。综合模型两次未能产生可核验的结构化结论；本次未生成模型结论。',
      },
    }

    const model = buildBriefReportModel(degradedLegacy)
    expect(model.executive.fromStructured).toBe(false)
    expect(model.executive.headline).not.toContain('综合模型两次未能产生')
    expect(model.executive.headline).toContain('强烈看多')
    expect(model.executive.keyDrivers.length).toBeGreaterThan(0)
    expect(model.executive.keyRisks.length).toBeGreaterThan(0)
    expect(model.executive.scenarios.length).toBeGreaterThan(0)
    expect(model.executive.coreThesis).toContain('技术面：')
  })

  it('escapes hostile HTML/XSS payloads and builds path-safe edition filenames', () => {
    const hostile: ResearchRunDetail = {
      ...richRun,
      ts_code: '../../<script>alert(1)</script>',
      run_id: '..\\evil',
      name: '<img src=x onerror=alert(1)>',
      model_name: '<b>bad</b>',
      brief: {
        ...richRun.brief,
        executive_brief: {
          ...richRun.brief.executive_brief!,
          headline: '标题 <script>window.pwned=1</script>',
          core_thesis: '正文 <img src=x onerror=alert(2)> & "引号"',
        },
      },
    }

    const html = renderResearchHtmlDocument(hostile, { includeDebate: true, includeSources: true })
    expect(html).not.toContain('<script>alert(1)</script>')
    expect(html).not.toContain('<script>window.pwned=1</script>')
    expect(html).not.toContain('<img src=x onerror=alert(1)>')
    expect(html).not.toContain('<img src=x onerror=alert(2)>')
    expect(html).toContain('&lt;script&gt;window.pwned=1&lt;/script&gt;')
    expect(html).toContain('&lt;img src=x onerror=alert(1)&gt;')

    expect(safeReportFilename(hostile)).toMatch(/^finscope-[A-Za-z0-9_-]+\.html$/)
    expect(safeReportFilename(hostile, { includeDebate: true, includeSources: true })).toMatch(/^finscope-[A-Za-z0-9_-]+-full\.html$/)
    expect(safeReportFilename(hostile)).not.toContain('..')
    expect(safeReportFilename(hostile)).not.toContain('/')
    expect(safeReportFilename(hostile)).not.toContain('\\')
  })

  it('downloads UTF-8 HTML with edition suffix and revokes object URL without external requests', () => {
    const click = vi.fn()
    const anchor = { href: '', download: '', click } as unknown as HTMLAnchorElement
    const createObjectURL = vi.fn(() => 'blob:finscope-html-v2')
    const revokeObjectURL = vi.fn()
    const env: HtmlDownloadEnvironment = {
      createObjectURL,
      revokeObjectURL,
      createAnchor: () => anchor,
    }
    const fetchSpy = vi.spyOn(globalThis, 'fetch')

    const conciseName = downloadResearchHtml(richRun, {}, env)
    expect(conciseName).toBe('finscope-600519_SH-run-rich-2026.html')
    expect(anchor.download).toBe('finscope-600519_SH-run-rich-2026.html')

    const fullName = downloadResearchHtml(richRun, { includeDebate: true, includeSources: true }, env)
    expect(fullName).toBe('finscope-600519_SH-run-rich-2026-full.html')
    expect(click).toHaveBeenCalledTimes(2)
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:finscope-html-v2')
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('collapses uncited bulk daily bars, omits duplicate event_analysis scaffold, and compacts long ID runs', () => {
    const repeatedIds = Array.from({ length: 12 }, (_, idx) => `tushare-daily-600121.SH-202607${String(idx + 10).padStart(2, '0')}`).join('、')
    const bulkSources: Record<string, { source_id: string; source_type: string; title: string; published_at: string; excerpt: string }> = {
      'src-ann-1': {
        source_id: 'src-ann-1',
        source_type: 'announcement',
        title: '三季报公告',
        published_at: '2026-10-30T08:00:00',
        excerpt: '归母净利润同比增长',
      },
      'derived-scorecard-1': {
        source_id: 'derived-scorecard-1',
        source_type: 'financial',
        title: '确定性关注评分 600121.SH',
        published_at: '2026-12-14T00:00:00',
        excerpt: `technical：来源 ${repeatedIds}，权重 40`,
      },
      'tushare-daily-600121.SH-20261214': {
        source_id: 'tushare-daily-600121.SH-20261214',
        source_type: 'market',
        title: 'Tushare 日线行情 600121.SH · 20261214',
        published_at: '2026-12-14T00:00:00',
        excerpt: '收盘 4.10',
      },
    }
    for (let i = 1; i <= 35; i += 1) {
      const day = String(i).padStart(2, '0')
      const id = `tushare-daily-600121.SH-202601${day}`
      bulkSources[id] = {
        source_id: id,
        source_type: 'market',
        title: `Tushare 日线行情 600121.SH · 202601${day}`,
        published_at: `2026-01-01T00:00:${day}`,
        excerpt: '历史日线快照',
      }
    }

    const realisticRun: ResearchRunDetail = {
      ...richRun,
      brief: {
        ...richRun.brief,
        assessments: [
          {
            agent_name: 'event_analysis',
            stance: 'fact',
            summary: '触发评分卡研究请求监控规则。',
            claims: [],
            evidence_ids: Object.keys(bulkSources),
            uncertainties: [],
            confidence: 1,
          },
          {
            agent_name: 'news_event_analyst',
            stance: 'fact',
            summary: '三季报显示主营稳健。',
            claims: ['三季报主营稳健'],
            evidence_ids: ['src-ann-1'],
            uncertainties: [],
            confidence: 0.85,
          },
          {
            agent_name: 'technical_analyst',
            stance: 'fact',
            summary: '短期均线企稳。',
            claims: ['短期均线企稳'],
            evidence_ids: ['tushare-daily-600121.SH-20261214'],
            uncertainties: [],
            confidence: 0.8,
          },
        ],
      },
      snapshot: {
        ...richRun.snapshot!,
        scorecard: {
          ...richRun.snapshot!.scorecard,
          factor_details: {
            technical: { score: 71.1, weight: 40, contribution: 28.4 },
            fundamental: { score: 45, weight: 25, contribution: 11.25 },
          },
        },
        sources: bulkSources,
      },
    }

    const model = buildBriefReportModel(realisticRun)
    expect(model.totalSourceCount).toBe(38)
    expect(model.sources).toHaveLength(3)
    expect(model.bulkMarketArchive?.count).toBe(35)
    expect(model.domainAssessments.news).toHaveLength(1)

    const html = renderResearchHtmlDocument(realisticRun, { includeDebate: true, includeSources: true })
    expect(html).toContain('历史日线批量归档')
    expect(html).toContain('tushare-daily-600121.SH-20260710 … tushare-daily-600121.SH-20260721（共 12 条日线来源）')
    expect(html).not.toContain('tushare-daily-600121.SH-20260715')
    expect(html).not.toContain('触发评分卡研究请求监控规则')
  })

  it('never drops or truncates frozen data_gaps, risk_not_covered, or unresolved sources in new or legacy reports', () => {
    const fourUncoveredRisks = ['ST/退市风险', '股权质押明细', '大股东减持计划', '重大诉讼与仲裁']
    const fiveGaps = ['缺口一', '缺口二', '缺口三', '缺口四', '缺口五']
    const fourUnresolved = ['miss-1', 'miss-2', 'miss-3', 'miss-4']
    const baseSnapshot = {
      ...richRun.snapshot!,
      scorecard: {
        ...richRun.snapshot!.scorecard,
        data_gaps: fiveGaps,
        risk_not_covered: fourUncoveredRisks,
      },
      data_gaps: ['快照缺口六'],
      unresolved_source_ids: fourUnresolved,
    }

    // 1. Structured executive_brief with a short model coverage_note must still preserve all frozen gaps/risks
    const newRunWithShortNote: ResearchRunDetail = {
      ...richRun,
      brief: {
        ...richRun.brief,
        executive_brief: {
          ...richRun.brief.executive_brief!,
          coverage_note: '模型补充说明：渠道动销为高频口径',
        },
      },
      snapshot: baseSnapshot,
    }
    const newHtml = renderResearchHtmlDocument(newRunWithShortNote)
    for (const item of [...fourUncoveredRisks, ...fiveGaps, '快照缺口六', ...fourUnresolved]) {
      expect(newHtml).toContain(item)
    }
    expect(newHtml).toContain('模型补充说明：渠道动销为高频口径')

    // 2. Legacy brief without executive_brief must also preserve all frozen gaps/risks without truncation
    const legacyRun: ResearchRunDetail = {
      ...richRun,
      brief: { ...richRun.brief, executive_brief: null },
      snapshot: baseSnapshot,
    }
    const legacyHtml = renderResearchHtmlDocument(legacyRun)
    for (const item of [...fourUncoveredRisks, ...fiveGaps, '快照缺口六', ...fourUnresolved]) {
      expect(legacyHtml).toContain(item)
    }

    // 3. Sources-only export (includeSources=true, includeDebate=false) includes manager citation anchors in thesis
    const sourcesOnlyHtml = renderResearchHtmlDocument(richRun, { includeDebate: false, includeSources: true })
    expect(sourcesOnlyHtml).toContain('核心引用依据：')
    expect(sourcesOnlyHtml).toContain('data-jump-source="S')

    // 4. Legacy brief with null snapshot keeps #sec-quant anchor for navigation
    const noSnapshotHtml = renderResearchHtmlDocument({ ...richRun, snapshot: null })
    expect(noSnapshotHtml).toContain('id="sec-quant"')
  })
})

it('shows the difference between V4 scoring placeholders, catalog entries and verified PDF excerpts', () => {
  const run = structuredClone(richRun)
  const snap = run.snapshot!
  snap.scorecard.factor_scores = { technical: 79.55, valuation: null }
  snap.scorecard.factor_details = { valuation: { weight: 20, contribution: null } }
  snap.sources['cninfo-body-test'] = {
    source_id: 'cninfo-body-test', source_type: 'announcement', published_at: run.created_at,
    title: '公告原文摘录', excerpt: '第2页 · 涉案金额待核实。', url: 'https://static.cninfo.com.cn/example.pdf',
  }
  const model = buildBriefReportModel(run)
  expect(model.evidenceNotes.join('')).toContain('中性值 50 计入 10')
  expect(model.prioritySources[0].excerpt).toContain('第2页')
  expect(renderResearchHtmlDocument(run)).toContain('附有可定位的 PDF 摘录')
  snap.scorecard.policy_version = 'other'
  expect(buildBriefReportModel(run).evidenceNotes.join('')).not.toContain('中性值')
})

it('首屏只截取完整句子，保留原文和逐条可核验引用', () => {
  const run = structuredClone(richRun)
  const thesis = '现金流仍需核实。营收增长 12.5%，净利变化 3%，毛利率 35%，负债率 42%。'
  run.brief.executive_brief!.core_thesis = thesis
  const report = buildBriefReportModel(run)
  expect(report.thesisPreview).toBe('现金流仍需核实。')
  expect(report.executive.coreThesis).toBe(thesis)
  expect(report.citedFacts.length).toBeGreaterThan(0)
  expect(report.citedFacts.every(f => f.sources.every(s => s.publishedAt && s.refCode))).toBe(true)
})
