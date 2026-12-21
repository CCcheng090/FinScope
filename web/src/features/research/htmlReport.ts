import type { ResearchRunDetail } from '../../types/api'
import {
  buildBriefReportModel,
  safeReportFilename,
  type BriefAssessmentView,
  type BriefClaimView,
  type BriefFactorItem,
  type BriefReportModel,
  type BriefScorecardView,
  type BriefSourceItem,
  type BriefTechnicalVotesView,
  type BriefVerdictView,
} from './briefReportModel'

export interface RenderHtmlOptions {
  /** Hide the standalone print toolbar when rendered inside the in-app preview iframe. */
  embeddedPreview?: boolean
  /** Override document <title> (e.g. safe filename stem when printing to PDF). */
  documentTitle?: string
}

export interface HtmlDownloadEnvironment {
  createObjectURL: (blob: Blob) => string
  revokeObjectURL: (url: string) => void
  createAnchor: () => HTMLAnchorElement
}

const defaultDownloadEnvironment: HtmlDownloadEnvironment = {
  createObjectURL: (blob) => URL.createObjectURL(blob),
  revokeObjectURL: (url) => URL.revokeObjectURL(url),
  createAnchor: () => document.createElement('a'),
}

export function escapeHtml(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function formatParagraphs(text: string): string {
  const paragraphs = text
    .split(/\n+/)
    .map((line) => line.trim())
    .filter(Boolean)
  if (paragraphs.length === 0) return '<p class="muted">暂无文字摘要。</p>'
  return paragraphs.map((paragraph) => `<p>${escapeHtml(paragraph)}</p>`).join('')
}

function renderEvidenceBadges(refs: string[], knownRefs: Set<string>, maxVisible = 14): string {
  if (refs.length === 0) {
    return '<span class="ev-empty">未保存证据标识</span>'
  }
  const visible = refs.slice(0, maxVisible)
  const badges = visible
    .map((ref) => {
      const safeRef = escapeHtml(ref)
      if (knownRefs.has(ref)) {
        return `<a class="ev-chip" href="#source-${safeRef}">[${safeRef}]</a>`
      }
      return `<span class="ev-chip ev-chip--raw">[${safeRef}]</span>`
    })
    .join('')
  if (refs.length > maxVisible) {
    return `${badges}<span class="ev-empty">等共 ${refs.length} 条证据</span>`
  }
  return badges
}

function renderFactorRow(factor: BriefFactorItem, showWeights: boolean): string {
  const widthPct = factor.score !== null ? Math.max(0, Math.min(100, Math.round(factor.score))) : 0
  let barTone = 'bar--neutral'
  if (!factor.covered || factor.score === null) barTone = 'bar--uncovered'
  else if (factor.score >= 70) barTone = 'bar--bull'
  else if (factor.score <= 40) barTone = 'bar--bear'

  const statusTone = factor.covered ? 'pill--ok' : 'pill--warn'
  const weightCell = showWeights
    ? `<td class="factor-weight num muted">${escapeHtml(factor.weightText ?? '—')}${factor.contributionText ? ` / ${escapeHtml(factor.contributionText)}` : ''}</td>`
    : ''
  return `
    <tr>
      <td class="factor-name">${escapeHtml(factor.label)}</td>
      <td class="factor-status"><span class="pill ${statusTone}">${escapeHtml(factor.statusLabel)}</span></td>
      <td class="factor-bar-cell">
        <div class="bar-track ${factor.covered ? '' : 'bar-track--uncovered'}">
          ${factor.covered ? `<div class="bar-fill ${barTone}" style="width:${widthPct}%"></div>` : ''}
        </div>
      </td>
      ${weightCell}
      <td class="factor-score num">${escapeHtml(factor.scoreText)}</td>
    </tr>
  `
}

function renderTechnicalVotes(votes: BriefTechnicalVotesView): string {
  const tiles = [
    { title: '震荡指标', rating: votes.oscRating, bear: votes.oscBear, neutral: votes.oscNeutral, bull: votes.oscBull },
    { title: '移动平均线', rating: votes.maRating, bear: votes.maBear, neutral: votes.maNeutral, bull: votes.maBull },
    { title: `技术汇总（${votes.tvTotal} 项）`, rating: votes.tvRating, bear: votes.tvBear, neutral: votes.tvNeutral, bull: votes.tvBull },
  ]
  const cards = tiles
    .map((tile) => {
      const total = Math.max(1, tile.bear + tile.neutral + tile.bull)
      const bearPct = Math.round((tile.bear / total) * 100)
      const neutralPct = Math.round((tile.neutral / total) * 100)
      const bullPct = Math.max(0, 100 - bearPct - neutralPct)
      return `
        <div class="vote-card">
          <div class="vote-card__head">
            <span class="vote-card__title">${escapeHtml(tile.title)}</span>
            <span class="pill pill--neutral">${escapeHtml(tile.rating)}</span>
          </div>
          <div class="vote-bar" aria-hidden="true">
            <span class="vote-bar__bear" style="width:${bearPct}%"></span>
            <span class="vote-bar__neutral" style="width:${neutralPct}%"></span>
            <span class="vote-bar__bull" style="width:${bullPct}%"></span>
          </div>
          <div class="vote-counts num">
            <span class="txt-bear">看空 ${tile.bear}</span>
            <span class="txt-muted">中立 ${tile.neutral}</span>
            <span class="txt-bull">看多 ${tile.bull}</span>
          </div>
        </div>
      `
    })
    .join('')

  return `
    <div class="subblock">
      <h3 class="subblock__title">技术指标多空投票分布</h3>
      <div class="vote-grid">${cards}</div>
    </div>
  `
}

function renderScorecardSection(model: BriefReportModel, knownRefs: Set<string>): string {
  if (!model.hasSnapshot || !model.scorecard) {
    return `
      <section class="report-section" id="sec-scorecard">
        <div class="section-header">
          <span class="section-num">01</span>
          <h2>确定性评分与风控边界</h2>
        </div>
        <div class="callout callout--warn">
          <strong>归档资料不可用</strong>
          <p>该历史简报生成时未保存评分或证据资料；系统遵守不可变归档边界，不会使用当前行情或最新财报回填历史简报。</p>
        </div>
      </section>
    `
  }

  const sc: BriefScorecardView = model.scorecard
  const metaParts: string[] = [`策略：${sc.styleLabel}`]
  if (sc.industryKindLabel) metaParts.push(`分类：${sc.industryKindLabel}`)
  if (sc.baseScoreText) metaParts.push(`基础分：${sc.baseScoreText}`)
  if (sc.riskPenalty !== null) metaParts.push(`风险扣分：${sc.riskPenalty}`)
  if (sc.asOfText) metaParts.push(`截面时间：${sc.asOfText}`)

  const showWeights = sc.factors.some((item) => item.weightText !== null)
  const factorTable = sc.factors.length > 0
    ? `
      <div class="subblock">
        <h3 class="subblock__title">因子分项得分与覆盖情况</h3>
        <table class="data-table factor-table">
          <thead>
            <tr>
              <th>评分维度</th>
              <th>覆盖状态</th>
              <th>得分分布（0–100）</th>
              ${showWeights ? '<th class="num">权重 / 贡献</th>' : ''}
              <th class="num">分值</th>
            </tr>
          </thead>
          <tbody>
            ${sc.factors.map((factor) => renderFactorRow(factor, showWeights)).join('')}
          </tbody>
        </table>
      </div>
    `
    : '<p class="muted">生成时的评分快照未包含分项因子明细。</p>'

  const hardRiskFlagsBlock = sc.hardRiskFlags.length > 0
    ? `
      <div class="callout callout--danger">
        <strong>已验证硬风险触发明细</strong>
        <ul class="bullet-list">
          ${sc.hardRiskFlags
            .map((flag) => {
              const refHtml = flag.sourceRef ? ` ${renderEvidenceBadges([flag.sourceRef], knownRefs)}` : ''
              return `<li><strong>${escapeHtml(flag.label)}</strong>（代码：<code>${escapeHtml(flag.code)}</code>）${refHtml}</li>`
            })
            .join('')}
        </ul>
      </div>
    `
    : ''

  const boundaryItems: string[] = []
  if (sc.dataGaps.length > 0) {
    boundaryItems.push(`<li><strong>生成时数据缺口：</strong>${escapeHtml(sc.dataGaps.join('；'))}</li>`)
  }
  if (sc.riskNotCovered.length > 0) {
    boundaryItems.push(`<li><strong>未覆盖风险项：</strong>${escapeHtml(sc.riskNotCovered.join('、'))}（未覆盖不代表无风险）</li>`)
  }
  if (model.unresolvedSourceIds.length > 0) {
    boundaryItems.push(
      `<li><strong>不可用来源快照：</strong>${escapeHtml(model.unresolvedSourceIds.join('、'))}（缺失不代表来源不存在或风险不存在）</li>`,
    )
  }

  const boundaryBlock = boundaryItems.length > 0
    ? `
      <div class="callout callout--warn">
        <strong>覆盖边界与缺失披露</strong>
        <ul class="bullet-list">${boundaryItems.join('')}</ul>
      </div>
    `
    : ''

  return `
    <section class="report-section" id="sec-scorecard">
      <div class="section-header">
        <span class="section-num">01</span>
        <h2>确定性评分与风控边界</h2>
      </div>
      <div class="meta-strip">${metaParts.map((part) => `<span>${escapeHtml(part)}</span>`).join('')}</div>
      ${hardRiskFlagsBlock}
      ${factorTable}
      ${sc.technicalVotes ? renderTechnicalVotes(sc.technicalVotes) : ''}
      ${boundaryBlock}
    </section>
  `
}

function renderVerdictSection(verdict: BriefVerdictView, sectionNum: string): string {
  const toneClassMap: Record<string, string> = {
    bull: 'pill--bull',
    bear: 'pill--bear',
    balanced: 'pill--info',
    warning: 'pill--warn',
  }

  const consensusHtml = verdict.consensusPoints.length > 0
    ? `
      <div class="subblock">
        <h3 class="subblock__title">多空共识要点</h3>
        <ul class="bullet-list">
          ${verdict.consensusPoints.map((point) => `<li>${escapeHtml(point)}</li>`).join('')}
        </ul>
      </div>
    `
    : ''

  const issuesHtml = verdict.issues.length > 0
    ? `
      <div class="subblock">
        <h3 class="subblock__title">分议题证据裁定</h3>
        <div class="issue-grid">
          ${verdict.issues
            .map((issue) => {
              const bullTags = issue.bullClaimIds
                .map((id) => `<span class="id-chip id-chip--bull">${escapeHtml(id)}</span>`)
                .join('')
              const bearTags = issue.bearClaimIds
                .map((id) => `<span class="id-chip id-chip--bear">${escapeHtml(id)}</span>`)
                .join('')
              return `
                <article class="issue-card">
                  <div class="issue-card__head">
                    <h4>${escapeHtml(issue.topic)}</h4>
                    <span class="pill ${toneClassMap[issue.verdictTone] ?? 'pill--neutral'}">${escapeHtml(issue.verdictLabel)}</span>
                  </div>
                  <p class="issue-card__body">${escapeHtml(issue.evidenceAssessment)}</p>
                  <div class="issue-card__cond"><strong>打破分歧观察条件：</strong>${escapeHtml(issue.resolutionCondition)}</div>
                  ${bullTags || bearTags ? `<div class="issue-card__refs">${bullTags}${bearTags}</div>` : ''}
                </article>
              `
            })
            .join('')}
        </div>
      </div>
    `
    : ''

  const triggersHtml = verdict.keyWatchTriggers.length > 0
    ? `
      <div class="subblock">
        <h3 class="subblock__title">未来 20 交易日关键验证信号</h3>
        <ol class="watch-list">
          ${verdict.keyWatchTriggers.map((trigger) => `<li>${escapeHtml(trigger)}</li>`).join('')}
        </ol>
      </div>
    `
    : ''

  return `
    <section class="report-section" id="sec-verdict">
      <div class="section-header">
        <span class="section-num">${sectionNum}</span>
        <h2>裁判分议题裁决与盯盘清单</h2>
        <div class="section-tags">
          <span class="pill pill--info num">完成 ${verdict.roundsCompleted} 轮交锋</span>
          <span class="pill pill--neutral">${escapeHtml(verdict.stoppedReasonLabel)}</span>
        </div>
      </div>
      ${consensusHtml}
      ${issuesHtml}
      ${triggersHtml}
    </section>
  `
}

function renderClaimCard(claim: BriefClaimView, knownRefs: Set<string>): string {
  const relationToneClass: Record<BriefClaimView['relationTone'], string> = {
    open: 'pill--info',
    rebut: 'pill--bull',
    defend: 'pill--purple',
    concede: 'pill--warn',
    synthesize: 'pill--info',
    neutral: 'pill--neutral',
  }

  const headLeft: string[] = []
  if (claim.claimId) headLeft.push(`<span class="id-chip num">${escapeHtml(claim.claimId)}</span>`)
  if (claim.relationLabel) {
    headLeft.push(`<span class="pill ${relationToneClass[claim.relationTone]}">${escapeHtml(claim.relationLabel)}</span>`)
  }
  for (const target of claim.targetPreviews) {
    headLeft.push(`<span class="id-chip id-chip--target num">针对 ${escapeHtml(target.claimId)}</span>`)
  }

  const targetPreviewHtml = claim.targetPreviews.length > 0
    ? `
      <div class="target-quote">
        ${claim.targetPreviews
          .map((target) => `<div><strong>回应 ${escapeHtml(target.claimId)}：</strong>${escapeHtml(target.excerpt)}</div>`)
          .join('')}
      </div>
    `
    : ''

  const invalidationHtml = claim.invalidationCondition
    ? `<div class="invalidation-note"><strong>失效 / 证伪条件：</strong>${escapeHtml(claim.invalidationCondition)}</div>`
    : ''

  const evidenceHtml = claim.evidenceRefs.length > 0
    ? `<div class="claim-ev">证据：${renderEvidenceBadges(claim.evidenceRefs, knownRefs)}</div>`
    : ''

  return `
    <div class="claim-card">
      ${headLeft.length > 0 ? `<div class="claim-card__meta">${headLeft.join('')}</div>` : ''}
      ${targetPreviewHtml}
      <p class="claim-card__text">${escapeHtml(claim.claim)}</p>
      ${invalidationHtml}
      ${evidenceHtml}
    </div>
  `
}

function renderAssessmentBody(
  assessment: BriefAssessmentView | null,
  emptyText: string,
  knownRefs: Set<string>,
): string {
  if (!assessment) {
    return `<p class="muted">${escapeHtml(emptyText)}</p>`
  }
  const claimsHtml = assessment.claims.length > 0
    ? `<div class="claim-stack">${assessment.claims.map((item) => renderClaimCard(item, knownRefs)).join('')}</div>`
    : '<p class="muted">未形成结构化论点（已披露数据缺口）。</p>'

  const uncertaintiesHtml = assessment.uncertainties.length > 0
    ? `<div class="uncertainty-box"><strong>待验证与边界：</strong>${escapeHtml(assessment.uncertainties.join('；'))}</div>`
    : ''

  const evidenceFooter = `<div class="assessment-footer">关联证据：${renderEvidenceBadges(assessment.evidenceRefs, knownRefs)}</div>`

  return `
    <div class="assessment-summary">${formatParagraphs(assessment.summary)}</div>
    ${claimsHtml}
    ${uncertaintiesHtml}
    ${evidenceFooter}
  `
}

function renderDebateSection(model: BriefReportModel, sectionNum: string, knownRefs: Set<string>): string {
  const blocks: string[] = []

  if (model.hasAdversarialDebate && model.debateRounds.length > 0) {
    for (const round of model.debateRounds) {
      blocks.push(`
        <div class="debate-round">
          <div class="debate-round__head">
            <h3>${escapeHtml(round.title)}</h3>
            <span class="pill pill--purple">${escapeHtml(round.badge)}</span>
          </div>
          <div class="two-col">
            <div class="side-card side-card--bull">
              <div class="side-card__head">
                <span class="side-title txt-bull">Bull · 多头阵营</span>
                ${round.bull?.confidencePct !== null && round.bull?.confidencePct !== undefined ? `<span class="num muted">置信度 ${round.bull.confidencePct}%</span>` : ''}
              </div>
              ${renderAssessmentBody(round.bull, '本轮无多头发言。', knownRefs)}
            </div>
            <div class="side-card side-card--bear">
              <div class="side-card__head">
                <span class="side-title txt-bear">Bear · 空头风控</span>
                ${round.bear?.confidencePct !== null && round.bear?.confidencePct !== undefined ? `<span class="num muted">置信度 ${round.bear.confidencePct}%</span>` : ''}
              </div>
              ${renderAssessmentBody(round.bear, '本轮无空头发言。', knownRefs)}
            </div>
          </div>
        </div>
      `)
    }
  } else {
    const bullBody = model.legacyBull.length > 0
      ? model.legacyBull.map((item) => renderAssessmentBody(item, '', knownRefs)).join('<hr class="soft-divider" />')
      : '<p class="muted">未保存正向研究依据。</p>'
    const bearBody = model.legacyBear.length > 0
      ? model.legacyBear.map((item) => renderAssessmentBody(item, '', knownRefs)).join('<hr class="soft-divider" />')
      : '<p class="muted">未保存风险反例或失效条件。</p>'
    blocks.push(`
      <div class="two-col">
        <div class="side-card side-card--bull">
          <div class="side-card__head"><span class="side-title txt-bull">Bull · 正向依据</span></div>
          ${bullBody}
        </div>
        <div class="side-card side-card--bear">
          <div class="side-card__head"><span class="side-title txt-bear">Bear · 风险反例</span></div>
          ${bearBody}
        </div>
      </div>
    `)
  }

  const managerBlock = model.managerAssessments.length > 0
    ? `
      <div class="subblock manager-block">
        <h3 class="subblock__title">综合研究经理 · 结论复核与待验证项</h3>
        ${model.managerAssessments
          .map((item) => `<div class="manager-card">${renderAssessmentBody(item, '', knownRefs)}</div>`)
          .join('')}
      </div>
    `
    : ''

  return `
    <section class="report-section" id="sec-debate">
      <div class="section-header">
        <span class="section-num">${sectionNum}</span>
        <h2>${model.hasAdversarialDebate ? '多空对抗交锋全记录' : '多空核心论据对照'}</h2>
      </div>
      ${blocks.join('')}
      ${managerBlock}
    </section>
  `
}

function renderDomainSection(model: BriefReportModel, sectionNum: string, knownRefs: Set<string>): string {
  const columns: Array<{ key: string; title: string; badgeClass: string; items: BriefAssessmentView[]; empty: string }> = [
    { key: 'technical', title: '技术面分析师', badgeClass: 'pill--info', items: model.domainAssessments.technical, empty: '技术面结论未覆盖。' },
    { key: 'fundamental', title: '基本面分析师', badgeClass: 'pill--purple', items: model.domainAssessments.fundamental, empty: '基本面结论未覆盖。' },
    { key: 'news', title: '公告与事件分析师', badgeClass: 'pill--warn', items: model.domainAssessments.news, empty: '公告与新闻事件结论未覆盖。' },
  ]

  const cardsHtml = columns
    .map((col) => {
      const confidence = col.items[0]?.confidencePct
      const body = col.items.length > 0
        ? col.items.map((item) => renderAssessmentBody(item, col.empty, knownRefs)).join('<hr class="soft-divider" />')
        : `<p class="muted">${escapeHtml(col.empty)}</p>`
      return `
        <article class="domain-card">
          <div class="domain-card__head">
            <span class="pill ${col.badgeClass}">${escapeHtml(col.title)}</span>
            ${confidence !== null && confidence !== undefined ? `<span class="num muted">置信度 ${confidence}%</span>` : ''}
          </div>
          ${body}
        </article>
      `
    })
    .join('')

  return `
    <section class="report-section" id="sec-domains">
      <div class="section-header">
        <span class="section-num">${sectionNum}</span>
        <h2>三大领域分析师可验证结论</h2>
      </div>
      <div class="domain-grid">${cardsHtml}</div>
    </section>
  `
}

function renderSourcesSection(model: BriefReportModel, sectionNum: string): string {
  const rowsHtml = model.sources.length > 0
    ? `
      <table class="data-table source-table">
        <thead>
          <tr>
            <th style="width:62px">编号</th>
            <th style="width:94px">来源类型</th>
            <th>标题与摘录</th>
            <th style="width:142px">发布时间</th>
          </tr>
        </thead>
        <tbody>
          ${model.sources
            .map((source: BriefSourceItem) => {
              const titleHtml = source.url
                ? `<a class="source-link" href="${escapeHtml(source.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(source.title)}</a>`
                : `<strong>${escapeHtml(source.title)}</strong>`
              return `
                <tr class="source-row" id="source-${escapeHtml(source.refCode)}">
                  <td class="num"><strong>[${escapeHtml(source.refCode)}]</strong></td>
                  <td><span class="pill pill--neutral">${escapeHtml(source.sourceTypeLabel)}</span></td>
                  <td>
                    <div class="source-title">${titleHtml}</div>
                    ${source.excerpt ? `<div class="source-excerpt">${escapeHtml(source.excerpt)}</div>` : ''}
                    <div class="source-id num">ID: ${escapeHtml(source.sourceId)}</div>
                  </td>
                  <td class="num muted">${escapeHtml(source.publishedAt)}</td>
                </tr>
              `
            })
            .join('')}
        </tbody>
      </table>
    `
    : '<p class="muted">当前归档快照未保存可展示的来源条目。</p>'

  const bulkArchiveHtml = model.bulkMarketArchive
    ? `
      <details class="bulk-archive">
        <summary>
          <strong>批量历史日线行情归档摘要</strong>（未逐条展开的 ${model.bulkMarketArchive.count} 条历史日线行情快照，覆盖 ${escapeHtml(model.bulkMarketArchive.fromDate)} 至 ${escapeHtml(model.bulkMarketArchive.toDate)}，点击展开完整索引）
        </summary>
        <div class="bulk-archive__body">
          <div class="muted" style="margin-bottom:8px">示例起止标识：<code>${escapeHtml(model.bulkMarketArchive.sampleIds.join(' → '))}</code></div>
          <ul class="bulk-archive__list num">
            ${model.bulkMarketArchive.items
              .map((item) => `<li><strong>[${escapeHtml(item.refCode)}]</strong> ${escapeHtml(item.title)}（<code>${escapeHtml(item.sourceId)}</code>）</li>`)
              .join('')}
          </ul>
        </div>
      </details>
    `
    : ''

  const unresolvedHtml = model.unresolvedSourceIds.length > 0
    ? `
      <div class="callout callout--warn">
        <strong>未解析来源快照提示</strong>
        <p>以下来源标识在归档时未解析出完整正文：<code>${escapeHtml(model.unresolvedSourceIds.join('、'))}</code>。缺失不代表来源不存在或风险不存在。</p>
      </div>
    `
    : ''

  return `
    <section class="report-section" id="sec-sources">
      <div class="section-header">
        <span class="section-num">${sectionNum}</span>
        <h2>可溯源证据附录</h2>
        <div class="section-tags">
          <span class="pill pill--info num">核心引用证据 ${model.sources.length} 条</span>
          ${model.bulkMarketArchive ? `<span class="pill pill--neutral num">归档总来源 ${model.totalSourceCount} 条</span>` : ''}
        </div>
      </div>
      ${rowsHtml}
      ${bulkArchiveHtml}
      ${unresolvedHtml}
    </section>
  `
}

const REPORT_CSS = `
:root {
  --paper-bg: #ffffff;
  --canvas-bg: #eef2f6;
  --ink-primary: #0f2744;
  --ink-body: #1e293b;
  --ink-muted: #526071;
  --line: #dbe3ec;
  --line-soft: #edf1f6;
  --surface-soft: #f7f9fc;
  --bull: #b91c1c;
  --bull-bg: #fef2f2;
  --bull-border: #fecaca;
  --bear: #0f766e;
  --bear-bg: #f0fdf4;
  --bear-border: #bbf7d0;
  --warn: #b45309;
  --warn-bg: #fffbeb;
  --warn-border: #fde68a;
  --info: #1d4ed8;
  --info-bg: #eff6ff;
  --info-border: #bfdbfe;
  --purple: #6d28d9;
  --purple-bg: #f5f3ff;
  --purple-border: #ddd6fe;
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0;
  padding: 28px 18px 48px;
  background: var(--canvas-bg);
  color: var(--ink-body);
  font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  font-size: 14px;
  line-height: 1.72;
  -webkit-font-smoothing: antialiased;
}
.num, code {
  font-variant-numeric: tabular-nums;
  font-family: "JetBrains Mono", "Cascadia Mono", Consolas, "Microsoft YaHei", monospace;
}
code {
  font-size: 12px;
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: var(--ink-primary);
}
.sheet {
  max-width: 960px;
  margin: 0 auto;
  background: var(--paper-bg);
  border: 1px solid #d5dfe9;
  border-radius: 10px;
  box-shadow: 0 14px 36px rgba(15, 39, 68, 0.08);
  overflow: hidden;
}
.masthead {
  background: linear-gradient(135deg, #0d213a 0%, #153559 100%);
  color: #f8fafc;
  padding: 14px 36px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  border-bottom: 3px solid #c99738;
}
.masthead__brand {
  display: flex;
  align-items: center;
  gap: 10px;
  font-weight: 700;
  letter-spacing: 0.04em;
  font-size: 13px;
}
.masthead__tag {
  font-size: 11px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.14);
  color: #e2e8f0;
  letter-spacing: 0.02em;
}
.masthead__actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.print-btn {
  appearance: none;
  border: 1px solid rgba(255, 255, 255, 0.34);
  background: rgba(255, 255, 255, 0.12);
  color: #ffffff;
  font-size: 12px;
  font-weight: 600;
  padding: 6px 14px;
  border-radius: 6px;
  cursor: pointer;
  font-family: inherit;
}
.print-btn:hover { background: rgba(255, 255, 255, 0.22); }
.content { padding: 30px 36px 36px; }
.cover {
  padding-bottom: 22px;
  border-bottom: 1.5px solid var(--ink-primary);
}
.cover__top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 20px;
  flex-wrap: wrap;
}
.cover h1 {
  margin: 0;
  font-size: 28px;
  line-height: 1.25;
  color: var(--ink-primary);
  letter-spacing: -0.01em;
}
.cover__code {
  display: inline-block;
  margin-left: 10px;
  font-size: 15px;
  font-weight: 600;
  color: var(--info);
  background: var(--info-bg);
  border: 1px solid var(--info-border);
  padding: 2px 10px;
  border-radius: 6px;
  vertical-align: middle;
}
.cover__meta {
  margin-top: 10px;
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  font-size: 12.5px;
  color: var(--ink-muted);
}
.cover__badges {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 6px;
}
.kpi-grid {
  margin-top: 20px;
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
}
.kpi-card {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 12px 14px;
  background: var(--surface-soft);
}
.kpi-card__label {
  font-size: 11.5px;
  color: var(--ink-muted);
  margin-bottom: 4px;
}
.kpi-card__value {
  font-size: 21px;
  font-weight: 700;
  color: var(--ink-primary);
  line-height: 1.25;
}
.kpi-card__sub {
  margin-top: 4px;
  font-size: 11.5px;
  color: var(--ink-muted);
}
.summary-box {
  margin-top: 20px;
  padding: 16px 20px;
  border-left: 4px solid var(--ink-primary);
  border-radius: 0 8px 8px 0;
  background: #f5f8fc;
}
.summary-box__title {
  font-size: 12.5px;
  font-weight: 700;
  color: var(--ink-primary);
  letter-spacing: 0.04em;
  margin-bottom: 6px;
}
.summary-box p { margin: 0 0 8px; font-size: 14.5px; line-height: 1.78; color: #0f172a; }
.summary-box p:last-child { margin-bottom: 0; }
.toc {
  margin-top: 18px;
  padding: 10px 14px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: #ffffff;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 14px;
  font-size: 12.5px;
}
.toc__label { font-weight: 700; color: var(--ink-primary); }
.toc a {
  color: var(--info);
  text-decoration: none;
  font-weight: 500;
}
.toc a:hover { text-decoration: underline; }
.report-section { margin-top: 30px; }
.section-header {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding-bottom: 8px;
  margin-bottom: 14px;
  border-bottom: 1.5px solid var(--line);
  break-after: avoid;
  page-break-after: avoid;
}
.section-num {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 6px;
  background: var(--ink-primary);
  color: #ffffff;
  font-size: 12px;
  font-weight: 700;
}
.section-header h2 {
  margin: 0;
  font-size: 18px;
  color: var(--ink-primary);
  font-weight: 700;
}
.section-tags { margin-left: auto; display: flex; gap: 6px; flex-wrap: wrap; }
.subblock { margin-top: 16px; }
.subblock__title {
  margin: 0 0 10px;
  font-size: 14px;
  font-weight: 700;
  color: var(--ink-primary);
  break-after: avoid;
  page-break-after: avoid;
}
.meta-strip {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 18px;
  padding: 9px 14px;
  border-radius: 7px;
  background: var(--surface-soft);
  border: 1px solid var(--line-soft);
  font-size: 12.5px;
  color: var(--ink-muted);
}
.pill {
  display: inline-block;
  font-size: 11.5px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: 999px;
  line-height: 1.4;
  white-space: nowrap;
}
.pill--ok { color: #0f766e; background: #ecfdf5; border: 1px solid #a7f3d0; }
.pill--bull { color: var(--bull); background: var(--bull-bg); border: 1px solid var(--bull-border); }
.pill--bear { color: var(--bear); background: var(--bear-bg); border: 1px solid var(--bear-border); }
.pill--warn { color: var(--warn); background: var(--warn-bg); border: 1px solid var(--warn-border); }
.pill--info { color: var(--info); background: var(--info-bg); border: 1px solid var(--info-border); }
.pill--purple { color: var(--purple); background: var(--purple-bg); border: 1px solid var(--purple-border); }
.pill--neutral { color: #475569; background: #f1f5f9; border: 1px solid #cbd5e1; }
.data-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.data-table th {
  text-align: left;
  padding: 8px 10px;
  background: var(--surface-soft);
  border-top: 1px solid var(--line);
  border-bottom: 1.5px solid var(--line);
  color: var(--ink-primary);
  font-weight: 700;
  font-size: 12px;
}
.data-table td {
  padding: 9px 10px;
  border-bottom: 1px solid var(--line-soft);
  vertical-align: top;
}
.factor-name { font-weight: 600; color: var(--ink-primary); width: 120px; }
.factor-status { width: 96px; }
.factor-weight { width: 118px; text-align: right; font-size: 12px; }
.factor-score { width: 88px; text-align: right; font-weight: 700; color: var(--ink-primary); }
.data-table th.num { text-align: right; }
.bar-track {
  height: 9px;
  border-radius: 999px;
  background: #e6edf5;
  overflow: hidden;
  margin-top: 6px;
}
.bar-track--uncovered {
  background: repeating-linear-gradient(45deg, #f1f5f9, #f1f5f9 6px, #e2e8f0 6px, #e2e8f0 12px);
}
.bar-fill { height: 100%; border-radius: 999px; }
.bar--bull { background: linear-gradient(90deg, #ef4444, #b91c1c); }
.bar--bear { background: linear-gradient(90deg, #14b8a6, #0f766e); }
.bar--neutral { background: linear-gradient(90deg, #60a5fa, #2563eb); }
.vote-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.vote-card {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 11px 13px;
  background: #ffffff;
  break-inside: avoid;
}
.vote-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.vote-card__title { font-weight: 700; font-size: 12.5px; color: var(--ink-primary); }
.vote-bar {
  display: flex;
  height: 7px;
  border-radius: 999px;
  overflow: hidden;
  background: #e2e8f0;
  margin-bottom: 8px;
}
.vote-bar__bear { background: #0f766e; }
.vote-bar__neutral { background: #94a3b8; }
.vote-bar__bull { background: #dc2626; }
.vote-counts {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  font-weight: 600;
}
.txt-bull { color: var(--bull); }
.txt-bear { color: var(--bear); }
.txt-muted, .muted { color: var(--ink-muted); }
.callout {
  margin-top: 14px;
  padding: 12px 16px;
  border-radius: 8px;
  border: 1px solid var(--line);
  font-size: 13px;
  break-inside: avoid;
}
.callout strong { display: block; margin-bottom: 4px; }
.callout p { margin: 4px 0 0; }
.callout--warn { background: var(--warn-bg); border-color: var(--warn-border); color: #78350f; }
.callout--danger { background: var(--bull-bg); border-color: var(--bull-border); color: #7f1d1d; }
.bullet-list { margin: 6px 0 0; padding-left: 18px; }
.bullet-list li { margin: 4px 0; }
.issue-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}
.issue-card {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 13px 15px;
  background: #ffffff;
  break-inside: avoid;
}
.issue-card__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.issue-card__head h4 { margin: 0; font-size: 14px; color: var(--ink-primary); }
.issue-card__body { margin: 0 0 8px; font-size: 13px; }
.issue-card__cond { font-size: 12px; color: var(--ink-muted); padding-top: 6px; border-top: 1px dashed var(--line); }
.issue-card__refs { margin-top: 8px; display: flex; flex-wrap: wrap; gap: 5px; }
.watch-list {
  margin: 0;
  padding-left: 20px;
  display: grid;
  gap: 6px;
}
.watch-list li {
  background: var(--info-bg);
  border: 1px solid var(--info-border);
  border-radius: 6px;
  padding: 7px 12px;
  font-size: 13px;
  color: #1e3a8a;
  break-inside: avoid;
}
.debate-round { margin-top: 18px; }
.debate-round:first-of-type { margin-top: 0; }
.debate-round__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
  break-after: avoid;
}
.debate-round__head h3 { margin: 0; font-size: 15px; color: var(--ink-primary); }
.two-col {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}
.side-card {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 14px 16px;
  background: #ffffff;
}
.side-card--bull { border-top: 3px solid var(--bull); background: linear-gradient(180deg, #fffafa 0%, #ffffff 64px); }
.side-card--bear { border-top: 3px solid var(--bear); background: linear-gradient(180deg, #f7fdfa 0%, #ffffff 64px); }
.side-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
  padding-bottom: 7px;
  border-bottom: 1px solid var(--line-soft);
}
.side-title { font-weight: 700; font-size: 13.5px; }
.assessment-summary p { margin: 0 0 10px; font-size: 13.5px; }
.claim-stack { display: grid; gap: 9px; }
.claim-card {
  border: 1px solid var(--line-soft);
  border-radius: 7px;
  padding: 10px 12px;
  background: #fafcff;
  break-inside: avoid;
}
.claim-card__meta {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-bottom: 6px;
}
.id-chip {
  font-size: 11px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 4px;
  background: #f1f5f9;
  border: 1px solid #cbd5e1;
  color: #334155;
}
.id-chip--bull { color: var(--bull); background: var(--bull-bg); border-color: var(--bull-border); }
.id-chip--bear { color: var(--bear); background: var(--bear-bg); border-color: var(--bear-border); }
.id-chip--target { color: #475569; background: #ffffff; }
.target-quote {
  margin-bottom: 6px;
  padding: 6px 9px;
  border-left: 2.5px solid #94a3b8;
  background: #f1f5f9;
  border-radius: 0 4px 4px 0;
  font-size: 12px;
  color: #475569;
}
.claim-card__text { margin: 0; font-size: 13px; line-height: 1.66; }
.invalidation-note {
  margin-top: 6px;
  padding: 5px 8px;
  border-radius: 5px;
  background: var(--warn-bg);
  border: 1px solid var(--warn-border);
  font-size: 12px;
  color: #78350f;
}
.claim-ev {
  margin-top: 6px;
  font-size: 11.5px;
  color: var(--ink-muted);
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px;
}
.ev-chip {
  display: inline-block;
  font-size: 11px;
  font-weight: 600;
  padding: 0 5px;
  border-radius: 4px;
  color: var(--info);
  background: var(--info-bg);
  border: 1px solid var(--info-border);
  text-decoration: none;
}
.ev-chip:hover { text-decoration: underline; }
.ev-chip--raw { color: #475569; background: #f1f5f9; border-color: #cbd5e1; }
.ev-empty { color: var(--ink-muted); font-size: 11.5px; }
.uncertainty-box {
  margin-top: 10px;
  padding: 8px 10px;
  border-radius: 6px;
  background: var(--warn-bg);
  border: 1px solid var(--warn-border);
  font-size: 12px;
  color: #78350f;
}
.assessment-footer {
  margin-top: 8px;
  font-size: 11.5px;
  color: var(--ink-muted);
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}
.manager-card {
  border: 1px solid var(--line);
  border-left: 3.5px solid var(--info);
  border-radius: 8px;
  padding: 14px 16px;
  background: #ffffff;
  margin-bottom: 10px;
}
.domain-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 14px;
}
.domain-card {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 14px 15px;
  background: #ffffff;
  break-inside: avoid;
}
.domain-card__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--line-soft);
}
.soft-divider { border: 0; border-top: 1px dashed var(--line); margin: 12px 0; }
.source-table { table-layout: fixed; }
.source-table td, .source-table th { overflow-wrap: anywhere; word-break: break-word; }
.source-row { break-inside: avoid; }
.source-title { font-size: 13px; color: var(--ink-primary); margin-bottom: 3px; }
.source-link { color: var(--info); font-weight: 600; text-decoration: none; }
.source-link:hover { text-decoration: underline; }
.source-excerpt { font-size: 12px; color: var(--ink-muted); margin-top: 2px; line-height: 1.55; }
.source-id { font-size: 11px; color: #7b8ba1; margin-top: 3px; }
.bulk-archive {
  margin-top: 14px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--surface-soft);
  padding: 10px 14px;
  font-size: 12.5px;
  color: var(--ink-body);
}
.bulk-archive summary { cursor: pointer; color: var(--ink-primary); }
.bulk-archive__body { margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--line); }
.bulk-archive__list {
  margin: 0;
  padding-left: 18px;
  max-height: 260px;
  overflow: auto;
  font-size: 11.5px;
  color: var(--ink-muted);
  display: grid;
  gap: 3px;
}
.report-footer {
  margin-top: 32px;
  padding-top: 16px;
  border-top: 1.5px solid var(--line);
  font-size: 12px;
  color: var(--ink-muted);
  display: grid;
  gap: 6px;
  break-inside: avoid;
  page-break-inside: avoid;
}
.report-footer__disclaimer {
  padding: 10px 14px;
  border-radius: 6px;
  background: var(--surface-soft);
  border: 1px solid var(--line);
  color: #334155;
  font-weight: 500;
}
@media (max-width: 820px) {
  body { padding: 12px 8px 28px; }
  .masthead { padding: 12px 18px; }
  .content { padding: 20px 18px 24px; }
  .kpi-grid, .two-col, .domain-grid, .vote-grid, .issue-grid { grid-template-columns: 1fr; }
  .cover__badges { align-items: flex-start; }
}
@page {
  size: A4 portrait;
  margin: 13mm 12mm 15mm 12mm;
}
@media print {
  * {
    -webkit-print-color-adjust: exact !important;
    print-color-adjust: exact !important;
  }
  body {
    background: #ffffff !important;
    padding: 0 !important;
    font-size: 12px;
    line-height: 1.58;
  }
  .sheet {
    max-width: 100%;
    border: none;
    border-radius: 0;
    box-shadow: none;
  }
  .masthead { padding: 10px 18px; }
  .content { padding: 16px 18px 20px; }
  .no-print { display: none !important; }
  .cover__top { flex-wrap: nowrap; }
  .cover__badges { align-items: flex-end; flex-shrink: 0; }
  .cover h1 { font-size: 22px; }
  .kpi-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
  .kpi-card { padding: 8px 10px; }
  .kpi-card__value { font-size: 17px; }
  .vote-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  .vote-card { padding: 8px 10px; }
  .two-col { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .domain-grid { grid-template-columns: 1fr; gap: 10px; }
  .issue-grid { grid-template-columns: 1fr; gap: 8px; }
  .report-section { margin-top: 20px; }
  .source-link { color: var(--ink-primary); text-decoration: none; }
}
`

export function renderResearchHtmlDocument(run: ResearchRunDetail, options: RenderHtmlOptions = {}): string {
  const model = buildBriefReportModel(run)
  const knownRefs = new Set(model.sources.map((item) => item.refCode))

  const sectionIndex = {
    verdict: model.verdict ? '02' : null,
    debate: model.verdict ? '03' : '02',
    domains: model.verdict ? '04' : '03',
    sources: model.verdict ? '05' : '04',
  }

  const tocLinks: Array<{ href: string; label: string }> = [
    { href: '#sec-summary', label: '核心结论' },
    { href: '#sec-scorecard', label: '01 评分与风控' },
  ]
  if (model.verdict) tocLinks.push({ href: '#sec-verdict', label: '02 裁判裁决' })
  tocLinks.push(
    { href: '#sec-debate', label: `${sectionIndex.debate} 多空交锋` },
    { href: '#sec-domains', label: `${sectionIndex.domains} 领域分析` },
    { href: '#sec-sources', label: `${sectionIndex.sources} 证据附录` },
  )

  const scoreValueHtml = model.scorecard
    ? `<span style="color:${escapeHtml(model.scorecard.ratingColor)}">${escapeHtml(model.scorecard.scoreText)}</span>`
    : '<span class="muted">未覆盖</span>'
  const ratingBadgeHtml = model.scorecard
    ? `<span class="pill" style="color:${escapeHtml(model.scorecard.ratingColor)};background:#ffffff;border:1px solid ${escapeHtml(model.scorecard.ratingColor)}">${escapeHtml(model.scorecard.ratingLabel)}</span>`
    : '<span class="pill pill--warn">评分未保存</span>'

  const hardRiskToneClass = model.scorecard?.hardRiskTriggered === true
    ? 'txt-bull'
    : model.scorecard?.hardRiskTriggered === false
      ? 'txt-bear'
      : 'muted'

  const titleText = options.documentTitle ?? `${model.stockName}（${model.tsCode}）· FinScope 研究简报`

  const printActionHtml = options.embeddedPreview
    ? ''
    : '<div class="masthead__actions no-print"><button type="button" class="print-btn" onclick="window.print()">打印 / 另存为 PDF</button></div>'

  const managerWarningHtml = model.managerWarning
    ? `
      <div class="callout callout--warn">
        <strong>综合校验提醒</strong>
        <p>前序领域与正反结论已保存，但最终综合结论未通过结构化校验；请结合各分析师结论与证据附录复核。</p>
      </div>
    `
    : ''

  return `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>${escapeHtml(titleText)}</title>
  <style>${REPORT_CSS}</style>
</head>
<body>
  <article class="sheet">
    <header class="masthead">
      <div class="masthead__brand">
        <span>FinScope · A 股结构化研究简报</span>
        <span class="masthead__tag">${escapeHtml(model.snapshotStateLabel)}</span>
      </div>
      ${printActionHtml}
    </header>

    <main class="content">
      <section class="cover" id="sec-summary">
        <div class="cover__top">
          <div>
            <h1>${escapeHtml(model.stockName)}<span class="cover__code num">${escapeHtml(model.tsCode)}</span></h1>
            <div class="cover__meta">
              <span>生成时间：<strong class="num">${escapeHtml(model.createdAtText)}</strong></span>
              <span>分析模型：<strong>${escapeHtml(model.modelName)}</strong></span>
              <span>归档编号：<code class="num">${escapeHtml(model.runId)}</code></span>
            </div>
          </div>
          <div class="cover__badges">
            ${ratingBadgeHtml}
            <span class="pill pill--neutral">${escapeHtml(model.riskLabel)}</span>
          </div>
        </div>

        <div class="kpi-grid">
          <div class="kpi-card">
            <div class="kpi-card__label">确定性综合评分</div>
            <div class="kpi-card__value num">${scoreValueHtml}</div>
            <div class="kpi-card__sub">${escapeHtml(model.scorecard ? model.scorecard.ratingLabel : '旧简报未保存评分')}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-card__label">评分数据覆盖率</div>
            <div class="kpi-card__value num">${escapeHtml(model.scorecard ? model.scorecard.coverageText : '未覆盖')}</div>
            <div class="kpi-card__sub">${escapeHtml(model.scorecard ? model.scorecard.styleLabel : '归档快照不可用')}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-card__label">硬风险熔断核查</div>
            <div class="kpi-card__value ${hardRiskToneClass}" style="font-size:15px;padding-top:3px">${escapeHtml(model.scorecard ? (model.scorecard.hardRiskTriggered === true ? '已触发熔断' : model.scorecard.hardRiskTriggered === false ? '未触发熔断' : '未覆盖') : '未覆盖')}</div>
            <div class="kpi-card__sub">${escapeHtml(model.scorecard ? model.scorecard.hardRiskLabel : '缺失不代表无风险')}</div>
          </div>
          <div class="kpi-card">
            <div class="kpi-card__label">论点证据完整度</div>
            <div class="kpi-card__value num">${model.evidenceCompletenessPct}%</div>
            <div class="kpi-card__sub">${escapeHtml(model.managerLabel)}</div>
          </div>
        </div>

        <div class="summary-box">
          <div class="summary-box__title">核心研究结论（EXECUTIVE SUMMARY）</div>
          ${formatParagraphs(model.finalSummary)}
        </div>
        ${managerWarningHtml}

        <nav class="toc no-print" aria-label="研报目录">
          <span class="toc__label">快速跳转</span>
          ${tocLinks.map((item) => `<a href="${item.href}">${escapeHtml(item.label)}</a>`).join('')}
        </nav>
      </section>

      ${renderScorecardSection(model, knownRefs)}
      ${model.verdict && sectionIndex.verdict ? renderVerdictSection(model.verdict, sectionIndex.verdict) : ''}
      ${renderDebateSection(model, sectionIndex.debate, knownRefs)}
      ${renderDomainSection(model, sectionIndex.domains, knownRefs)}
      ${renderSourcesSection(model, sectionIndex.sources)}

      <footer class="report-footer">
        <div class="report-footer__disclaimer">免责声明：${escapeHtml(model.disclaimer)}</div>
        <div class="num">本报告由 FinScope 从冻结归档快照直接生成（归档号 ${escapeHtml(model.runId)} · 归档时间 ${escapeHtml(model.generatedAtText)}），所有未覆盖或缺失项目均已如实披露，不构成投资建议或交易指令。</div>
      </footer>
    </main>
  </article>
</body>
</html>`
}

export function downloadResearchHtml(
  run: ResearchRunDetail,
  environment: HtmlDownloadEnvironment = defaultDownloadEnvironment,
): string {
  const html = renderResearchHtmlDocument(run, { embeddedPreview: false })
  const filename = safeReportFilename(run, 'html')
  const blob = new Blob([html], { type: 'text/html;charset=utf-8' })
  const url = environment.createObjectURL(blob)
  try {
    const anchor = environment.createAnchor()
    anchor.href = url
    anchor.download = filename
    anchor.click()
  } finally {
    environment.revokeObjectURL(url)
  }
  return filename
}
