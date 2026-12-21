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
    final_summary: '评级为 strong_bull，基本面现金流稳健且技术面呈多头排列，但需关注批价波动与估值分位。',
    risk_level: 'medium',
    evidence_completeness: 0.86,
    action: 'review',
    generated_at: '2026-12-18T16:30:00',
    disclaimer: '仅用于研究辅助，不构成任何投资建议。',
    event: { title: '主动发起深度研究', summary: '多空 2 轮对抗辩论' },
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
            relation: 'rebut',
            target_claim_ids: ['bull_r1_1'],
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

describe('briefReportModel & htmlReport', () => {
  it('renders structured Chinese HTML without [object Object], escaped backslashes, raw slugs, or prompt_version', () => {
    const model = buildBriefReportModel(richRun)
    expect(model.scorecard?.ratingLabel).toBe('强烈看多')
    expect(model.scorecard?.factors.find((item) => item.key === 'risk_lowvol')?.scoreText).toBe('未覆盖')
    expect(model.sources.find((item) => item.sourceId === 'src-fin-1')?.url).toMatch(/^https:\/\//)
    expect(model.sources.find((item) => item.sourceId === 'src-ann-1')?.url).toBeNull()

    const html = renderResearchHtmlDocument(richRun)

    // No raw object dumps, backslash clutter, raw English agent/rating slugs, or internal prompt_version
    expect(html).not.toContain('[object Object]')
    expect(html).not.toContain('600519\\.SH')
    expect(html).not.toContain('strong_bull')
    expect(html).not.toContain('bull_researcher')
    expect(html).not.toContain('technical_analyst')
    expect(html).not.toContain('debate-v3-r2@secret-prompt-tag')
    expect(html).not.toContain('<script')

    // Rich Chinese structure present
    expect(html).toContain('贵州茅台')
    expect(html).toContain('600519.SH')
    expect(html).toContain('评级为强烈看多')
    expect(html).toContain('中线防追高均衡')
    expect(html).toContain('技术指标多空投票分布')
    expect(html).toContain('看多 18')
    expect(html).toContain('低波回撤')
    expect(html).toContain('未覆盖')
    expect(html).toContain('股权质押明细')
    expect(html).toContain('src-missing-9')
    expect(html).toContain('缺失不代表来源不存在或风险不存在')
    expect(html).toContain('裁判分议题裁决与盯盘清单')
    expect(html).toContain('多空势均力敌')
    expect(html).toContain('Round 1 · 并行独立立论')
    expect(html).toContain('交叉反驳')
    const finRef = model.sources.find((item) => item.sourceId === 'src-fin-1')?.refCode
    expect(finRef).toBeTruthy()
    expect(html).toContain(`href="#source-${finRef}"`)
    expect(html).toContain('https://www.cninfo.com.cn/new/disclosure/detail?stockCode=600519')
    expect(html).not.toContain('javascript:alert(1)')
    expect(html).toContain('@media print')
  })

  it('escapes hostile HTML/XSS payloads and builds path-safe filenames', () => {
    const hostile: ResearchRunDetail = {
      ...richRun,
      ts_code: '../../<script>alert(1)</script>',
      run_id: '..\\evil',
      name: '<img src=x onerror=alert(1)>',
      model_name: '<b>bad</b>',
      brief: {
        ...richRun.brief,
        final_summary: '结论 <script>window.pwned=1</script> & "引号"',
      },
    }

    const html = renderResearchHtmlDocument(hostile)
    expect(html).not.toContain('<script>alert(1)</script>')
    expect(html).not.toContain('<script>window.pwned=1</script>')
    expect(html).not.toContain('<img src=x onerror=alert(1)>')
    expect(html).toContain('&lt;script&gt;window.pwned=1&lt;/script&gt;')
    expect(html).toContain('&lt;img src=x onerror=alert(1)&gt;')

    const filename = safeReportFilename(hostile, 'html')
    expect(filename).toMatch(/^finscope-[A-Za-z0-9_-]+\.html$/)
    expect(filename).not.toContain('..')
    expect(filename).not.toContain('/')
    expect(filename).not.toContain('\\')
  })

  it('explicitly labels legacy briefs with null snapshots as unavailable without fabricating data', () => {
    const legacy: ResearchRunDetail = {
      ...richRun,
      snapshot_state: 'legacy_missing',
      snapshot: null,
    }
    const html = renderResearchHtmlDocument(legacy)
    expect(html).toContain('归档资料不可用')
    expect(html).toContain('不会使用当前行情或最新财报回填历史简报')
    expect(html).toContain('未覆盖')
  })

  it('downloads a UTF-8 HTML file and revokes object URL without external requests', () => {
    const click = vi.fn()
    const anchor = { href: '', download: '', click } as unknown as HTMLAnchorElement
    const createObjectURL = vi.fn(() => 'blob:finscope-html-1')
    const revokeObjectURL = vi.fn()
    const env: HtmlDownloadEnvironment = {
      createObjectURL,
      revokeObjectURL,
      createAnchor: () => anchor,
    }
    const fetchSpy = vi.spyOn(globalThis, 'fetch')

    const filename = downloadResearchHtml(richRun, env)

    expect(filename).toBe('finscope-600519_SH-run-rich-2026.html')
    expect(anchor.download).toBe('finscope-600519_SH-run-rich-2026.html')
    expect(anchor.href).toBe('blob:finscope-html-1')
    expect(click).toHaveBeenCalledOnce()
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:finscope-html-1')
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('collapses uncited bulk daily market bars, omits duplicate event_analysis scaffold, and shows factor weights', () => {
    const bulkSources: Record<string, { source_id: string; source_type: string; title: string; published_at: string; excerpt: string }> = {
      'src-ann-1': {
        source_id: 'src-ann-1',
        source_type: 'announcement',
        title: '三季报公告',
        published_at: '2026-10-30T08:00:00',
        excerpt: '归母净利润同比增长',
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
    expect(model.totalSourceCount).toBe(37)
    expect(model.sources).toHaveLength(2)
    expect(model.bulkMarketArchive?.count).toBe(35)
    expect(model.domainAssessments.news).toHaveLength(1)
    expect(model.domainAssessments.news[0].summary).toContain('三季报显示主营稳健')

    const html = renderResearchHtmlDocument(realisticRun)
    expect(html).toContain('批量历史日线行情归档摘要')
    expect(html).toContain('核心引用证据 2 条')
    expect(html).toContain('归档总来源 37 条')
    expect(html).toContain('权重 / 贡献')
    expect(html).toContain('40% / +28.4')
    expect(html).not.toContain('触发评分卡研究请求监控规则')
  })

  it('compacts long runs of daily source IDs inside derived scorecard excerpts while keeping bounds', () => {
    const repeatedIds = Array.from({ length: 12 }, (_, idx) => `tushare-daily-600121.SH-202607${String(idx + 10).padStart(2, '0')}`).join('、')
    const runWithScorecardSource: ResearchRunDetail = {
      ...richRun,
      snapshot: {
        ...richRun.snapshot!,
        sources: {
          'derived-scorecard-1': {
            source_id: 'derived-scorecard-1',
            source_type: 'financial',
            title: '确定性关注评分 600121.SH',
            published_at: '2026-12-14T00:00:00',
            excerpt: `technical：来源 ${repeatedIds}，权重 40`,
          },
        },
      },
    }

    const html = renderResearchHtmlDocument(runWithScorecardSource)
    expect(html).toContain('tushare-daily-600121.SH-20260710 … tushare-daily-600121.SH-20260721（共 12 条日线来源）')
    expect(html).not.toContain('tushare-daily-600121.SH-20260715')
  })
})
