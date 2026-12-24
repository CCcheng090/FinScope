import type { ResearchRunDetail } from '../../types/api'
import {
  buildBriefReportModel,
  safeReportFilename,
  type BriefAssessmentView,
  type BriefClaimView,
  type BriefFactorItem,
  type BriefReportModel,
  type BriefScenarioView,
  type BriefScorecardView,
  type BriefSourceItem,
  type BriefTechnicalVotesView,
  type BriefVerdictView,
} from './briefReportModel'

export interface HtmlReportOptions {
  /** Include multi-round Bull/Bear debate, manager review, and domain analysts tab (default: false). */
  includeDebate?: boolean
  /** Include searchable source provenance appendix tab and inline anchor links (default: false). */
  includeSources?: boolean
  /** Hint when embedded inside the in-app preview iframe. */
  embeddedPreview?: boolean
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
  if (paragraphs.length === 0) return '<p class="mut">暂无文字摘要。</p>'
  return paragraphs.map((paragraph) => `<p>${escapeHtml(paragraph)}</p>`).join('')
}

function renderEvidenceBadges(
  refs: string[],
  knownRefs: Set<string>,
  linkToSources: boolean,
  maxVisible = 12,
): string {
  if (refs.length === 0) return ''
  const visible = refs.slice(0, maxVisible)
  const badges = visible
    .map((ref) => {
      const safeRef = escapeHtml(ref)
      if (linkToSources && knownRefs.has(ref)) {
        return `<a class="ev-chip" href="#source-${safeRef}" data-jump-source="${safeRef}">[${safeRef}]</a>`
      }
      return `<span class="ev-chip ev-chip--raw">[${safeRef}]</span>`
    })
    .join('')
  if (refs.length > maxVisible) {
    return `${badges}<span class="ev-more">等 ${refs.length} 条</span>`
  }
  return badges
}

function renderFactorRow(factor: BriefFactorItem, showWeights: boolean): string {
  const widthPct = factor.score !== null ? Math.max(0, Math.min(100, Math.round(factor.score))) : 0
  let barClass = 'fill-mid'
  if (!factor.covered || factor.score === null) barClass = 'fill-none'
  else if (factor.score >= 70) barClass = 'fill-up'
  else if (factor.score <= 40) barClass = 'fill-down'

  const weightCell = showWeights
    ? `<td class="num-r mut">${escapeHtml(factor.weightText ?? '—')}${factor.contributionText ? ` / ${escapeHtml(factor.contributionText)}` : ''}</td>`
    : ''
  return `
    <tr>
      <td><b>${escapeHtml(factor.label)}</b></td>
      <td><span class="tag ${factor.covered ? 'ok' : 'mut-tag'}">${escapeHtml(factor.statusLabel)}</span></td>
      <td class="bar-col">
        <div class="bar-track ${factor.covered ? '' : 'bar-track--empty'}">
          ${factor.covered ? `<span class="bar-fill ${barClass}" style="width:${widthPct}%"></span>` : ''}
        </div>
      </td>
      ${weightCell}
      <td class="num-r"><b>${escapeHtml(factor.scoreText)}</b></td>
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
        <div class="vote-tile">
          <div class="vote-tile__head">
            <span>${escapeHtml(tile.title)}</span>
            <span class="tag">${escapeHtml(tile.rating)}</span>
          </div>
          <div class="vote-track" aria-hidden="true">
            <span class="vt-down" style="width:${bearPct}%"></span>
            <span class="vt-mid" style="width:${neutralPct}%"></span>
            <span class="vt-up" style="width:${bullPct}%"></span>
          </div>
          <div class="vote-nums num-r">
            <span class="down">看空 ${tile.bear}</span>
            <span class="mut">中立 ${tile.neutral}</span>
            <span class="up">看多 ${tile.bull}</span>
          </div>
        </div>
      `
    })
    .join('')

  return `
    <div class="subsec">
      <h3>技术指标多空投票分布</h3>
      <div class="vote-grid">${cards}</div>
    </div>
  `
}

function renderQuantPanel(
  model: BriefReportModel,
  knownRefs: Set<string>,
  linkToSources: boolean,
  sectionNum: string,
): string {
  if (!model.hasSnapshot || !model.scorecard) {
    const legacyCoverage = model.executive.coverageNote
      ? `<div class="coverage-note"><b>数据覆盖备注：</b>${escapeHtml(model.executive.coverageNote)}</div>`
      : ''
    return `
      <div class="card" id="sec-quant">
        <h2><span class="n">${sectionNum}</span>量化画像与数据覆盖</h2>
        <p class="mut">该历史归档未保存生成时的量化评分快照。</p>
        ${legacyCoverage}
      </div>
    `
  }

  const sc: BriefScorecardView = model.scorecard
  const showWeights = sc.factors.some((item) => item.weightText !== null)
  const metaItems: string[] = [`策略：${sc.styleLabel}`]
  if (sc.industryKindLabel) metaItems.push(`分类：${sc.industryKindLabel}`)
  if (sc.baseScoreText) metaItems.push(`基础分：${sc.baseScoreText}`)
  if (sc.riskPenalty !== null && sc.riskPenalty > 0) metaItems.push(`软风险扣分：−${sc.riskPenalty}`)
  if (sc.asOfText) metaItems.push(`数据截面：${sc.asOfText}`)

  const hardRiskHtml = sc.hardRiskFlags.length > 0
    ? `
      <div class="box bad">
        <b>已触发硬风险项</b>
        <ul>
          ${sc.hardRiskFlags
            .map((flag) => {
              const refHtml = flag.sourceRef ? ` ${renderEvidenceBadges([flag.sourceRef], knownRefs, linkToSources)}` : ''
              return `<li><b>${escapeHtml(flag.label)}</b>（<code>${escapeHtml(flag.code)}</code>）${refHtml}</li>`
            })
            .join('')}
        </ul>
      </div>
    `
    : ''

  const factorTable = sc.factors.length > 0
    ? `
      <table>
        <thead>
          <tr>
            <th>维度</th>
            <th>覆盖</th>
            <th>得分分布（0–100）</th>
            ${showWeights ? '<th class="num-r">权重 / 贡献</th>' : ''}
            <th class="num-r">分值</th>
          </tr>
        </thead>
        <tbody>
          ${sc.factors.map((factor) => renderFactorRow(factor, showWeights)).join('')}
        </tbody>
      </table>
    `
    : '<p class="mut">本次快照未记录分项因子明细。</p>'

  const coverageFoot = model.executive.coverageNote
    ? `<div class="coverage-note"><b>数据覆盖备注：</b>${escapeHtml(model.executive.coverageNote)}</div>`
    : ''

  return `
    <div class="card" id="sec-quant">
      <h2><span class="n">${sectionNum}</span>量化画像与分项拆解</h2>
      <p class="lead">${escapeHtml(metaItems.join(' · '))}</p>
      ${hardRiskHtml}
      ${factorTable}
      ${sc.technicalVotes ? renderTechnicalVotes(sc.technicalVotes) : ''}
      ${coverageFoot}
    </div>
  `
}

function renderExecutivePanel(model: BriefReportModel, knownRefs: Set<string>, linkToSources: boolean): string {
  const exec = model.executive

  const driversHtml = exec.keyDrivers.length > 0
    ? `<ul>${exec.keyDrivers.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul>`
    : '<p class="mut">暂无突出的正向支撑亮点。</p>'

  const risksHtml = exec.keyRisks.length > 0
    ? `<ul>${exec.keyRisks.map((item) => `<li>${escapeHtml(item)}</li>`).join('')}</ul>`
    : '<p class="mut">当前覆盖维度未见显著负面压制。</p>'

  const scenariosHtml = exec.scenarios.length > 0
    ? `
      <div class="scenario-grid">
        ${exec.scenarios
          .map((item: BriefScenarioView, idx: number) => {
            const code = String.fromCharCode(65 + idx)
            return `
              <article class="scenario-card">
                <div class="scenario-card__k">${code} · ${escapeHtml(item.label)}</div>
                <div class="scenario-card__row"><span class="sc-label">触发条件</span><p>${escapeHtml(item.condition)}</p></div>
                <div class="scenario-card__row"><span class="sc-label">逻辑推演</span><p>${escapeHtml(item.implication)}</p></div>
                <div class="scenario-card__metric"><b>关键观察指标：</b>${escapeHtml(item.watchMetric)}</div>
              </article>
            `
          })
          .join('')}
      </div>
    `
    : ''

  const checklistHtml = exec.watchChecklist.length > 0
    ? `
      <div class="subsec">
        <div class="check-head">
          <h3>后续跟踪清单（可点击勾选）</h3>
          <span class="tag num-r" data-check-progress="true">已核对 0 / ${exec.watchChecklist.length}</span>
        </div>
        <ul class="watch-checks">
          ${exec.watchChecklist
            .map(
              (item, idx) => `
                <li>
                  <label class="watch-check-item">
                    <input type="checkbox" data-watch-check="${idx}" />
                    <span>${escapeHtml(item)}</span>
                  </label>
                </li>
              `,
            )
            .join('')}
        </ul>
      </div>
    `
    : ''

  const scenarioAndWatchCard = scenariosHtml || checklistHtml
    ? `
      <div class="card" id="sec-scenarios">
        <h2><span class="n">03</span>情景推演与跟踪清单</h2>
        <p class="lead">基于客观条件拆解后续可能演化路径与关键观察信号，便于持续复盘核对。</p>
        ${scenariosHtml}
        ${checklistHtml}
      </div>
    `
    : ''

  const compactScoreCard = renderQuantPanel(model, knownRefs, linkToSources, scenarioAndWatchCard ? '04' : '03')

  const managerRefs = Array.from(
    new Set(model.managerAssessments.flatMap((item) => item.evidenceRefs)),
  )
  const thesisEvidenceHtml = linkToSources && managerRefs.length > 0
    ? `<div class="ev-row" style="margin-top:12px">核心引用依据：${renderEvidenceBadges(managerRefs, knownRefs, true)}</div>`
    : ''

  const integrityAlertHtml = model.debateIntegrity.bannerMessage
    ? `<div class="box warn" style="margin-bottom:14px"><b>${escapeHtml(model.debateIntegrity.status === 'unknown' ? '历史记录无法确认双边完整性' : '双边辩论完整性提示')}：</b>${escapeHtml(model.debateIntegrity.bannerMessage)}</div>`
    : ''

  return `
    ${integrityAlertHtml}
    <div class="card" id="sec-thesis">
      <h2><span class="n">01</span>核心研判</h2>
      <div class="thesis-body">${formatParagraphs(exec.coreThesis)}</div>
      ${model.evidenceNotes.map(note => `<p class="coverage-note">${escapeHtml(note)}</p>`).join('')}
      ${thesisEvidenceHtml}
      ${linkToSources && model.citedFacts.length ? model.citedFacts.map(fact =>
        `<div class="ev-row">${escapeHtml(fact.claim)} ${renderEvidenceBadges(fact.sources.map(source => source.refCode), knownRefs, true)}</div>`
      ).join('') : ''}
    </div>

    <div class="card" id="sec-balance">
      <h2><span class="n">02</span>核心看点 vs 主要风险</h2>
      <p class="lead">左右对照呈现当前支撑逻辑与核心压制因素，快速识别矛盾焦点。</p>
      <div class="two-col">
        <div class="stance-box stance-box--up">
          <div class="stance-box__title up">核心看点与支撑</div>
          ${driversHtml}
        </div>
        <div class="stance-box stance-box--down">
          <div class="stance-box__title down">主要风险与压制</div>
          ${risksHtml}
        </div>
      </div>
    </div>

    ${scenarioAndWatchCard}
    ${compactScoreCard}
  `
}

function renderClaimCard(claim: BriefClaimView, knownRefs: Set<string>, linkToSources: boolean): string {
  const headChips: string[] = []
  if (claim.claimId) headChips.push(`<span class="id-chip num-r">${escapeHtml(claim.claimId)}</span>`)
  if (claim.relationLabel) headChips.push(`<span class="tag">${escapeHtml(claim.relationLabel)}</span>`)
  for (const target of claim.targetPreviews) {
    headChips.push(`<span class="id-chip num-r">回应 ${escapeHtml(target.claimId)}</span>`)
  }

  const targetHtml = claim.targetPreviews.length > 0
    ? `
      <div class="quote-box">
        ${claim.targetPreviews
          .map((t) => `<div><b>${escapeHtml(t.claimId)}：</b>${escapeHtml(t.excerpt)}</div>`)
          .join('')}
      </div>
    `
    : ''

  const invalidationHtml = claim.invalidationCondition
    ? `<div class="inv-line"><b>失效条件：</b>${escapeHtml(claim.invalidationCondition)}</div>`
    : ''

  const evHtml = renderEvidenceBadges(claim.evidenceRefs, knownRefs, linkToSources)

  return `
    <div class="claim-item">
      ${headChips.length > 0 ? `<div class="claim-item__head">${headChips.join('')}</div>` : ''}
      ${targetHtml}
      <p>${escapeHtml(claim.claim)}</p>
      ${invalidationHtml}
      ${evHtml ? `<div class="ev-row">依据：${evHtml}</div>` : ''}
    </div>
  `
}

function renderAssessmentBlock(
  assessment: BriefAssessmentView | null,
  emptyText: string,
  knownRefs: Set<string>,
  linkToSources: boolean,
): string {
  if (!assessment) return `<p class="mut">${escapeHtml(emptyText)}</p>`
  const claimsHtml = assessment.claims.length > 0
    ? `<div class="claim-list">${assessment.claims.map((c) => renderClaimCard(c, knownRefs, linkToSources)).join('')}</div>`
    : ''
  const uncHtml = assessment.uncertainties.length > 0
    ? `<div class="unc-note"><b>待验证边界：</b>${escapeHtml(assessment.uncertainties.join('；'))}</div>`
    : ''
  const evHtml = renderEvidenceBadges(assessment.evidenceRefs, knownRefs, linkToSources)
  const outcomeNoteHtml = assessment.outcomeNotice && assessment.claims.length === 0
    ? `<p class="mut"><b>状态说明：</b>${escapeHtml(assessment.outcomeNotice)}</p>`
    : ''
  return `
    <div class="assess-summary">${formatParagraphs(assessment.summary)}</div>
    ${outcomeNoteHtml}
    ${claimsHtml}
    ${uncHtml}
    ${evHtml ? `<div class="ev-row">关联证据：${evHtml}</div>` : ''}
  `
}

function renderVerdictCard(verdict: BriefVerdictView): string {
  const toneMap: Record<string, string> = {
    bull: 'no',
    bear: 'ok',
    balanced: 'info-tag',
    warning: 'warn-tag',
  }
  const stopTagClass = verdict.stoppedReasonTone === 'positive'
    ? 'ok'
    : verdict.stoppedReasonTone === 'warning'
      ? 'warn-tag'
      : ''
  const consensusHtml = verdict.consensusPoints.length > 0
    ? `<div class="subsec"><h3>多空共识</h3><ul>${verdict.consensusPoints.map((p) => `<li>${escapeHtml(p)}</li>`).join('')}</ul></div>`
    : ''
  const issuesHtml = verdict.issues.length > 0
    ? `
      <div class="subsec">
        <h3>分议题裁定</h3>
        <div class="two-col">
          ${verdict.issues
            .map(
              (issue) => `
                <article class="issue-card">
                  <div class="issue-card__head">
                    <b>${escapeHtml(issue.topic)}</b>
                    <span class="tag ${toneMap[issue.verdictTone] ?? ''}">${escapeHtml(issue.verdictLabel)}</span>
                  </div>
                  <p>${escapeHtml(issue.evidenceAssessment)}</p>
                  <div class="mut" style="font-size:12px;margin-top:6px"><b>观察条件：</b>${escapeHtml(issue.resolutionCondition)}</div>
                </article>
              `,
            )
            .join('')}
        </div>
      </div>
    `
    : ''
  return `
    <div class="card" data-debate-group="verdict">
      <h2><span class="n">裁</span>裁判分议题裁决 <span class="tag ${stopTagClass}">共 ${verdict.roundsCompleted} 轮 · ${escapeHtml(verdict.stoppedReasonLabel)}</span></h2>
      ${consensusHtml}
      ${issuesHtml}
    </div>
  `
}

function renderDebatePanel(model: BriefReportModel, knownRefs: Set<string>, linkToSources: boolean): string {
  const integrityNoticeHtml = model.debateIntegrity.bannerMessage
    ? `<div class="box warn" data-debate-group="verdict" style="margin-bottom:14px"><b>双边辩论完整性：</b>${escapeHtml(model.debateIntegrity.bannerMessage)}</div>`
    : ''
  const verdictHtml = model.verdict ? renderVerdictCard(model.verdict) : ''

  const roundsHtml = model.hasAdversarialDebate && model.debateRounds.length > 0
    ? model.debateRounds
        .map(
          (round, idx) => `
            <details class="card debate-details" data-debate-group="rounds" ${idx === 0 ? 'open' : ''}>
              <summary class="debate-summary">
                <span><b>${escapeHtml(round.title)}</b> <span class="tag">${escapeHtml(round.badge)}</span></span>
                <span class="mut" style="font-size:12px">点击展开 / 收起</span>
              </summary>
              <div class="two-col" style="margin-top:14px">
                <div class="stance-box stance-box--up">
                  <div class="stance-box__title up">Bull · 多头视角${round.bull?.confidencePct !== null && round.bull?.confidencePct !== undefined ? ` <span class="mut num-r" style="font-weight:400">置信度 ${round.bull.confidencePct}%</span>` : ''}</div>
                  ${renderAssessmentBlock(round.bull, '本轮无多头发言。', knownRefs, linkToSources)}
                </div>
                <div class="stance-box stance-box--down">
                  <div class="stance-box__title down">Bear · 空头风控${round.bear?.confidencePct !== null && round.bear?.confidencePct !== undefined ? ` <span class="mut num-r" style="font-weight:400">置信度 ${round.bear.confidencePct}%</span>` : ''}</div>
                  ${renderAssessmentBlock(round.bear, '本轮无空头发言。', knownRefs, linkToSources)}
                </div>
              </div>
            </details>
          `,
        )
        .join('')
    : `
      <div class="card" data-debate-group="rounds">
        <h2><span class="n">辩</span>多空核心论据</h2>
        <div class="two-col">
          <div class="stance-box stance-box--up">
            <div class="stance-box__title up">Bull · 正向依据</div>
            ${model.legacyBull.length > 0 ? model.legacyBull.map((item) => renderAssessmentBlock(item, '', knownRefs, linkToSources)).join('<hr class="soft-hr" />') : '<p class="mut">未保存正向依据。</p>'}
          </div>
          <div class="stance-box stance-box--down">
            <div class="stance-box__title down">Bear · 风险反例</div>
            ${model.legacyBear.length > 0 ? model.legacyBear.map((item) => renderAssessmentBlock(item, '', knownRefs, linkToSources)).join('<hr class="soft-hr" />') : '<p class="mut">未保存风险反例。</p>'}
          </div>
        </div>
      </div>
    `

  const domains: Array<{ title: string; items: BriefAssessmentView[]; empty: string }> = [
    { title: '技术面分析师', items: model.domainAssessments.technical, empty: '技术面结论未覆盖。' },
    { title: '基本面分析师', items: model.domainAssessments.fundamental, empty: '基本面结论未覆盖。' },
    { title: '公告与事件分析师', items: model.domainAssessments.news, empty: '公告与事件结论未覆盖。' },
  ]
  const domainHtml = `
    <div class="card" data-debate-group="domains">
      <h2><span class="n">域</span>三大领域分析师原始结论</h2>
      <div class="domain-grid">
        ${domains
          .map(
            (col) => `
              <article class="domain-box">
                <div class="domain-box__head">
                  <b>${escapeHtml(col.title)}</b>
                  ${col.items[0]?.confidencePct !== null && col.items[0]?.confidencePct !== undefined ? `<span class="mut num-r" style="font-size:12px">置信度 ${col.items[0].confidencePct}%</span>` : ''}
                </div>
                ${col.items.length > 0 ? col.items.map((item) => renderAssessmentBlock(item, col.empty, knownRefs, linkToSources)).join('<hr class="soft-hr" />') : `<p class="mut">${escapeHtml(col.empty)}</p>`}
              </article>
            `,
          )
          .join('')}
      </div>
    </div>
  `

  return `
    <div class="filter-bar" role="group" aria-label="按分析阶段筛选">
      <button type="button" class="chip-btn is-active" data-debate-filter="all">全部过程</button>
      ${model.verdict ? '<button type="button" class="chip-btn" data-debate-filter="verdict">裁判裁决</button>' : ''}
      <button type="button" class="chip-btn" data-debate-filter="rounds">多空交锋</button>
      <button type="button" class="chip-btn" data-debate-filter="domains">三大分析师</button>
    </div>
    ${integrityNoticeHtml}
    ${verdictHtml}
    ${roundsHtml}
    ${domainHtml}
  `
}

function renderSourcesPanel(model: BriefReportModel): string {
  const uniqueTypes = Array.from(new Set(model.sources.map((s) => s.sourceTypeLabel)))
  const filterChips = uniqueTypes
    .map((label) => `<button type="button" class="chip-btn" data-source-type="${escapeHtml(label)}">${escapeHtml(label)}</button>`)
    .join('')

  const rowsHtml = model.sources.length > 0
    ? `
      <table class="source-table">
        <thead>
          <tr>
            <th style="width:60px">编号</th>
            <th style="width:88px">类型</th>
            <th>标题与摘录</th>
            <th style="width:136px" class="num-r">时间</th>
          </tr>
        </thead>
        <tbody>
          ${model.sources
            .map((source: BriefSourceItem) => {
              const titleHtml = source.url
                ? `<a class="src-link" href="${escapeHtml(source.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(source.title)}</a>`
                : `<b>${escapeHtml(source.title)}</b>`
              const searchKey = `${source.refCode} ${source.sourceTypeLabel} ${source.title} ${source.excerpt} ${source.sourceId}`.toLowerCase()
              return `
                <tr class="src-row" id="source-${escapeHtml(source.refCode)}" data-source-row="true" data-source-kind="${escapeHtml(source.sourceTypeLabel)}" data-search="${escapeHtml(searchKey)}">
                  <td class="num-r" style="text-align:left"><b>[${escapeHtml(source.refCode)}]</b></td>
                  <td><span class="tag">${escapeHtml(source.sourceTypeLabel)}</span></td>
                  <td>
                    <div>${titleHtml}</div>
                    ${source.excerpt ? `<div class="src-excerpt">${escapeHtml(source.excerpt)}</div>` : ''}
                    <div class="src-id num-r">${escapeHtml(source.sourceId)}</div>
                  </td>
                  <td class="num-r mut">${escapeHtml(source.publishedAt)}</td>
                </tr>
              `
            })
            .join('')}
        </tbody>
      </table>
    `
    : '<p class="mut">当前归档未保存证据来源记录。</p>'

  const bulkHtml = model.bulkMarketArchive
    ? `
      <details class="bulk-box">
        <summary>
          <b>历史日线批量归档</b>（${model.bulkMarketArchive.count} 条历史日线快照，覆盖 ${escapeHtml(model.bulkMarketArchive.fromDate)} 至 ${escapeHtml(model.bulkMarketArchive.toDate)}，点击展开索引）
        </summary>
        <ul class="bulk-list">
          ${model.bulkMarketArchive.items
            .map((item) => `<li><b>[${escapeHtml(item.refCode)}]</b> ${escapeHtml(item.title)}（<code>${escapeHtml(item.sourceId)}</code>）</li>`)
            .join('')}
        </ul>
      </details>
    `
    : ''

  const unresolvedHtml = model.unresolvedSourceIds.length > 0
    ? `<div class="coverage-note"><b>未解析来源标识：</b><code>${escapeHtml(model.unresolvedSourceIds.join('、'))}</code></div>`
    : ''

  return `
    <div class="card">
      <h2>
        <span class="n">源</span>可溯源证据库
        <span class="tag num-r">核心引用 ${model.sources.length} 条${model.bulkMarketArchive ? ` · 总归档 ${model.totalSourceCount} 条` : ''}</span>
      </h2>
      <div class="source-tools">
        <input type="search" class="src-search" placeholder="搜索标题、指标、公告关键词或编号（如 S1）…" aria-label="搜索证据来源" data-source-search="true" />
        <div class="filter-bar" role="group" aria-label="按来源类型筛选">
          <button type="button" class="chip-btn is-active" data-source-type="all">全部类型</button>
          ${filterChips}
        </div>
      </div>
      ${rowsHtml}
      <p class="mut" data-source-empty="true" hidden>未匹配到符合条件的来源记录。</p>
      ${bulkHtml}
      ${unresolvedHtml}
    </div>
  `
}

const REPORT_CSS = `
:root {
  --bg: #f4f5f7;
  --card: #ffffff;
  --ink: #14181f;
  --ink2: #3c4655;
  --mut: #6b7684;
  --line: #e3e7ee;
  --line-soft: #eef1f6;
  --soft: #f8fafc;
  --head-bg: #111827;
  --head-ink: #ffffff;
  --head-mut: #9ca3af;
  --head-line: #273244;
  --up: #c8342c;
  --up-bg: #fdf4f3;
  --up-line: #f6d5d3;
  --down: #187a52;
  --down-bg: #f1f9f4;
  --down-line: #cde7d8;
  --amber: #a85a12;
  --amber-bg: #fdf8f0;
  --amber-line: #f2dfc4;
  --blue: #1f5fa8;
  --blue-bg: #eff6ff;
  --blue-line: #c7ddfb;
  --shadow: 0 2px 10px rgba(17, 24, 39, 0.04);
}
html[data-theme="dark"] {
  --bg: #0c1017;
  --card: #151b24;
  --ink: #f1f5f9;
  --ink2: #cbd5e1;
  --mut: #94a3b8;
  --line: #253041;
  --line-soft: #1d2635;
  --soft: #1a2230;
  --head-bg: #0b1220;
  --head-ink: #f8fafc;
  --head-mut: #94a3b8;
  --head-line: #223047;
  --up: #f87171;
  --up-bg: rgba(248, 113, 113, 0.09);
  --up-line: rgba(248, 113, 113, 0.28);
  --down: #34d399;
  --down-bg: rgba(52, 211, 153, 0.09);
  --down-line: rgba(52, 211, 153, 0.28);
  --amber: #fbbf24;
  --amber-bg: rgba(251, 191, 36, 0.09);
  --amber-line: rgba(251, 191, 36, 0.28);
  --blue: #60a5fa;
  --blue-bg: rgba(96, 165, 250, 0.12);
  --blue-line: rgba(96, 165, 250, 0.3);
  --shadow: none;
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0;
  background: var(--bg);
  color: var(--ink);
  font: 14.5px/1.72 -apple-system, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", sans-serif;
  padding: 22px 16px 56px;
  -webkit-font-smoothing: antialiased;
}
.wrap { max-width: 960px; margin: 0 auto; }
.num-r, code {
  font-variant-numeric: tabular-nums;
  font-family: ui-monospace, "JetBrains Mono", Consolas, "Microsoft YaHei", monospace;
}
code {
  background: var(--soft);
  border: 1px solid var(--line);
  padding: 1px 5px;
  border-radius: 4px;
  font-size: 12px;
}
.head {
  background: var(--head-bg);
  color: var(--head-ink);
  border-radius: 12px;
  padding: 22px 26px;
  margin-bottom: 14px;
  border: 1px solid var(--head-line);
}
.head__top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}
.head__kicker {
  font-size: 11.5px;
  letter-spacing: 0.08em;
  color: var(--head-mut);
}
.head__tools { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.verdict-pill {
  font-size: 11.5px;
  font-weight: 700;
  padding: 3px 10px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.12);
  color: #f8fafc;
  border: 1px solid rgba(255, 255, 255, 0.2);
}
.theme-btn {
  appearance: none;
  border: 1px solid rgba(255, 255, 255, 0.22);
  background: rgba(255, 255, 255, 0.08);
  color: #e5e7eb;
  font: 600 11.5px/1 inherit;
  padding: 6px 10px;
  border-radius: 6px;
  cursor: pointer;
}
.theme-btn:hover { background: rgba(255, 255, 255, 0.16); }
.head__title-row {
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
  margin: 10px 0 6px;
}
.head h1 {
  margin: 0;
  font-size: 26px;
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: -0.01em;
}
.head__code {
  font-size: 13.5px;
  color: #93c5fd;
  background: rgba(59, 130, 246, 0.18);
  border: 1px solid rgba(147, 197, 253, 0.28);
  padding: 2px 8px;
  border-radius: 5px;
}
.head__headline {
  margin: 4px 0 0;
  font-size: 16px;
  line-height: 1.5;
  color: #e2e8f0;
  font-weight: 500;
}
.head__nums {
  display: flex;
  gap: 22px;
  flex-wrap: wrap;
  margin-top: 16px;
  padding-top: 14px;
  border-top: 1px solid var(--head-line);
}
.head__nums > div { font-size: 11px; color: var(--head-mut); }
.head__nums b {
  display: block;
  font-size: 17px;
  color: #ffffff;
  margin-top: 2px;
  font-variant-numeric: tabular-nums;
}
.nav-bar {
  position: sticky;
  top: 10px;
  z-index: 20;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  flex-wrap: wrap;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 10px;
  padding: 8px 12px;
  margin-bottom: 14px;
  box-shadow: var(--shadow);
}
.tabs { display: flex; gap: 6px; flex-wrap: wrap; }
.tab-btn {
  appearance: none;
  border: 1px solid transparent;
  background: transparent;
  color: var(--ink2);
  font: 600 13px/1.3 inherit;
  padding: 6px 12px;
  border-radius: 7px;
  cursor: pointer;
}
.tab-btn:hover { background: var(--soft); color: var(--ink); }
.tab-btn.is-active {
  background: var(--head-bg);
  color: #ffffff;
}
.tab-link {
  display: inline-block;
  color: var(--ink2);
  text-decoration: none;
  font: 600 12.5px/1.3 inherit;
  padding: 6px 10px;
  border-radius: 7px;
}
.tab-link:hover { background: var(--soft); color: var(--blue); }
.mode-btn {
  appearance: none;
  border: 1px solid var(--line);
  background: var(--soft);
  color: var(--ink2);
  font: 600 12px/1.2 inherit;
  padding: 6px 10px;
  border-radius: 7px;
  cursor: pointer;
}
.mode-btn:hover { border-color: var(--blue); color: var(--blue); }
.mode-btn.is-active { background: var(--blue-bg); border-color: var(--blue-line); color: var(--blue); }
.panel[hidden] { display: none !important; }
.card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: 11px;
  padding: 20px 22px;
  margin-bottom: 14px;
  box-shadow: var(--shadow);
}
h2 {
  font-size: 16px;
  font-weight: 700;
  margin: 0 0 12px;
  padding-bottom: 9px;
  border-bottom: 1.5px solid var(--line);
  display: flex;
  align-items: center;
  gap: 9px;
  flex-wrap: wrap;
}
h2 .n {
  background: var(--ink);
  color: var(--card);
  min-width: 22px;
  height: 22px;
  padding: 0 5px;
  border-radius: 5px;
  font-size: 11px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
}
h3 { font-size: 13.5px; font-weight: 700; margin: 0 0 8px; color: var(--ink); }
.lead { font-size: 12.5px; color: var(--mut); margin: -4px 0 13px; }
.subsec { margin-top: 16px; }
.thesis-body p { margin: 0 0 10px; color: var(--ink); font-size: 14.5px; line-height: 1.78; }
.thesis-body p:last-child { margin-bottom: 0; }
.two-col { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 13px; }
.stance-box {
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 14px 16px;
  background: var(--soft);
}
.stance-box--up { border-top: 3px solid var(--up); background: var(--up-bg); border-color: var(--up-line); }
.stance-box--down { border-top: 3px solid var(--down); background: var(--down-bg); border-color: var(--down-line); }
.stance-box__title { font-size: 13.5px; font-weight: 700; margin-bottom: 8px; }
.stance-box ul { margin: 0; padding-left: 18px; }
.stance-box li { margin: 6px 0; font-size: 13.5px; line-height: 1.65; color: var(--ink); }
.up { color: var(--up); }
.down { color: var(--down); }
.mut { color: var(--mut); }
.scenario-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: 12px; }
.scenario-card {
  border: 1px solid var(--line);
  border-radius: 9px;
  padding: 14px 15px;
  background: var(--soft);
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.scenario-card__k { font-size: 13px; font-weight: 700; color: var(--blue); }
.scenario-card__row p { margin: 2px 0 0; font-size: 13px; color: var(--ink); line-height: 1.6; }
.sc-label { font-size: 11px; font-weight: 700; color: var(--mut); letter-spacing: 0.04em; }
.scenario-card__metric {
  margin-top: auto;
  padding-top: 8px;
  border-top: 1px dashed var(--line);
  font-size: 12px;
  color: var(--ink2);
}
.check-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; }
.watch-checks { list-style: none; margin: 0; padding: 0; display: grid; gap: 7px; }
.watch-check-item {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  padding: 9px 12px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--soft);
  cursor: pointer;
  font-size: 13.5px;
}
.watch-check-item input { margin-top: 4px; width: 15px; height: 15px; accent-color: var(--blue); cursor: pointer; }
.watch-check-item.is-done { opacity: 0.6; text-decoration: line-through; }
table { width: 100%; border-collapse: collapse; font-size: 13.5px; }
th {
  text-align: left;
  font-size: 11.5px;
  font-weight: 600;
  color: var(--mut);
  padding: 8px 9px;
  border-bottom: 1.5px solid var(--line);
  background: var(--soft);
}
td { padding: 9px; border-bottom: 1px solid var(--line-soft); vertical-align: top; }
tbody tr:last-child td { border-bottom: none; }
.num-r { text-align: right; }
th.num-r { text-align: right; }
.bar-col { width: 34%; min-width: 120px; }
.bar-track {
  height: 9px;
  border-radius: 999px;
  background: var(--line-soft);
  overflow: hidden;
  margin-top: 6px;
}
.bar-track--empty {
  background: repeating-linear-gradient(45deg, var(--soft), var(--soft) 5px, var(--line-soft) 5px, var(--line-soft) 10px);
}
.bar-fill { display: block; height: 100%; border-radius: 999px; }
.fill-up { background: var(--up); }
.fill-down { background: var(--down); }
.fill-mid { background: var(--blue); }
.tag {
  display: inline-block;
  font-size: 11px;
  font-weight: 600;
  padding: 2px 7px;
  border-radius: 4px;
  background: var(--soft);
  border: 1px solid var(--line);
  color: var(--ink2);
  white-space: nowrap;
}
.tag.ok { background: var(--down-bg); border-color: var(--down-line); color: var(--down); }
.tag.no { background: var(--up-bg); border-color: var(--up-line); color: var(--up); }
.tag.info-tag { background: var(--blue-bg); border-color: var(--blue-line); color: var(--blue); }
.tag.warn-tag { background: var(--amber-bg); border-color: var(--amber-line); color: var(--amber); }
.tag.mut-tag { color: var(--mut); }
.vote-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
.vote-tile {
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 11px 13px;
  background: var(--soft);
}
.vote-tile__head { display: flex; justify-content: space-between; align-items: center; gap: 6px; font-size: 12.5px; font-weight: 700; margin-bottom: 8px; }
.vote-track { display: flex; height: 7px; border-radius: 999px; overflow: hidden; background: var(--line); margin-bottom: 8px; }
.vt-down { background: var(--down); }
.vt-mid { background: #94a3b8; }
.vt-up { background: var(--up); }
.vote-nums { display: flex; justify-content: space-between; font-size: 12px; font-weight: 600; }
.box { border-radius: 8px; padding: 12px 14px; margin: 10px 0 14px; font-size: 13px; }
.box.bad { background: var(--up-bg); border: 1px solid var(--up-line); border-left: 3px solid var(--up); }
.box ul { margin: 6px 0 0; padding-left: 18px; }
.coverage-note {
  margin-top: 14px;
  padding: 9px 12px;
  border-radius: 7px;
  background: var(--soft);
  border: 1px solid var(--line);
  font-size: 12px;
  color: var(--mut);
}
.filter-bar { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; }
.chip-btn {
  appearance: none;
  border: 1px solid var(--line);
  background: var(--card);
  color: var(--ink2);
  font: 600 12px/1.2 inherit;
  padding: 5px 11px;
  border-radius: 999px;
  cursor: pointer;
}
.chip-btn:hover { border-color: var(--blue); color: var(--blue); }
.chip-btn.is-active { background: var(--ink); color: var(--card); border-color: var(--ink); }
.debate-details summary { list-style: none; cursor: pointer; display: flex; justify-content: space-between; align-items: center; gap: 10px; }
.debate-details summary::-webkit-details-marker { display: none; }
.assess-summary p { margin: 0 0 9px; font-size: 13.5px; }
.claim-list { display: grid; gap: 8px; margin-top: 8px; }
.claim-item { border: 1px solid var(--line); border-radius: 7px; padding: 10px 12px; background: var(--card); }
.claim-item__head { display: flex; gap: 5px; flex-wrap: wrap; margin-bottom: 6px; }
.claim-item p { margin: 0; font-size: 13px; line-height: 1.62; }
.id-chip { font-size: 11px; font-weight: 600; padding: 1px 6px; border-radius: 4px; background: var(--soft); border: 1px solid var(--line); color: var(--ink2); }
.quote-box { margin-bottom: 6px; padding: 6px 9px; border-left: 2.5px solid var(--mut); background: var(--soft); font-size: 12px; color: var(--ink2); border-radius: 0 4px 4px 0; }
.inv-line, .unc-note { margin-top: 7px; padding: 6px 9px; border-radius: 5px; background: var(--amber-bg); border: 1px solid var(--amber-line); font-size: 12px; color: var(--ink2); }
.ev-row { margin-top: 7px; font-size: 11.5px; color: var(--mut); display: flex; gap: 4px; flex-wrap: wrap; align-items: center; }
.ev-chip { display: inline-block; font-size: 11px; font-weight: 600; padding: 0 5px; border-radius: 4px; background: var(--blue-bg); border: 1px solid var(--blue-line); color: var(--blue); text-decoration: none; }
.ev-chip:hover { text-decoration: underline; }
.ev-chip--raw { background: var(--soft); border-color: var(--line); color: var(--mut); }
.ev-more { font-size: 11px; color: var(--mut); }
.issue-card { border: 1px solid var(--line); border-radius: 8px; padding: 12px 14px; background: var(--soft); }
.issue-card__head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 6px; }
.issue-card p { margin: 0; font-size: 13px; }
.domain-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
.domain-box { border: 1px solid var(--line); border-radius: 9px; padding: 13px 14px; background: var(--soft); }
.domain-box__head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 9px; padding-bottom: 7px; border-bottom: 1px solid var(--line); }
.soft-hr { border: 0; border-top: 1px dashed var(--line); margin: 10px 0; }
.source-tools { display: grid; gap: 10px; margin-bottom: 10px; }
.src-search {
  width: 100%;
  padding: 8px 12px;
  border-radius: 8px;
  border: 1px solid var(--line);
  background: var(--soft);
  color: var(--ink);
  font: 13.5px/1.4 inherit;
}
.src-search:focus { outline: none; border-color: var(--blue); }
.source-table { table-layout: fixed; }
.source-table td, .source-table th { overflow-wrap: anywhere; word-break: break-word; }
.src-link { color: var(--blue); font-weight: 600; text-decoration: none; }
.src-link:hover { text-decoration: underline; }
.src-excerpt { font-size: 12px; color: var(--ink2); margin-top: 3px; line-height: 1.55; }
.src-id { font-size: 11px; color: var(--mut); margin-top: 3px; text-align: left; }
.src-row.is-highlight { background: var(--blue-bg); transition: background 0.4s ease; }
.bulk-box { margin-top: 14px; padding: 10px 12px; border-radius: 8px; border: 1px solid var(--line); background: var(--soft); font-size: 12.5px; }
.bulk-box summary { cursor: pointer; }
.bulk-list { margin: 10px 0 0; padding-left: 18px; max-height: 240px; overflow: auto; font-size: 11.5px; color: var(--mut); }
footer {
  margin-top: 26px;
  padding-top: 14px;
  border-top: 1px solid var(--line);
  font-size: 12px;
  color: var(--mut);
  text-align: center;
  line-height: 1.8;
}
@media (max-width: 780px) {
  body { padding: 12px 10px 40px; }
  .head { padding: 18px; }
  .card { padding: 16px; }
  .two-col, .vote-grid, .domain-grid { grid-template-columns: 1fr; }
}
`

/**
 * Pure static client-side script with zero dynamic string interpolation.
 * All dynamic data is pre-escaped in HTML text/data-* attributes to prevent XSS.
 */
const REPORT_SCRIPT = `
(function () {
  var root = document.documentElement;
  var tabButtons = Array.prototype.slice.call(document.querySelectorAll('[data-tab-target]'));
  var panels = Array.prototype.slice.call(document.querySelectorAll('[data-tab-panel]'));
  var expandBtn = document.querySelector('[data-expand-all]');
  var themeBtn = document.querySelector('[data-toggle-theme]');
  var expandAll = false;
  var activeTab = tabButtons.length > 0 ? tabButtons[0].getAttribute('data-tab-target') : 'summary';

  function syncTabs() {
    tabButtons.forEach(function (btn) {
      var target = btn.getAttribute('data-tab-target');
      btn.classList.toggle('is-active', !expandAll && target === activeTab);
    });
    panels.forEach(function (panel) {
      var id = panel.getAttribute('data-tab-panel');
      panel.hidden = !expandAll && id !== activeTab;
    });
    if (expandBtn) {
      expandBtn.classList.toggle('is-active', expandAll);
      expandBtn.textContent = expandAll ? '切回分页阅读' : '展开全部章节';
    }
  }

  tabButtons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      expandAll = false;
      activeTab = btn.getAttribute('data-tab-target') || 'summary';
      syncTabs();
    });
  });

  if (expandBtn) {
    expandBtn.addEventListener('click', function () {
      expandAll = !expandAll;
      syncTabs();
    });
  }

  if (themeBtn) {
    themeBtn.addEventListener('click', function () {
      var next = root.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
      root.setAttribute('data-theme', next);
      themeBtn.textContent = next === 'dark' ? '切换浅色' : '切换深色';
    });
  }

  var watchChecks = Array.prototype.slice.call(document.querySelectorAll('[data-watch-check]'));
  var checkProgress = document.querySelector('[data-check-progress]');
  function syncChecks() {
    var done = 0;
    watchChecks.forEach(function (box) {
      var checked = Boolean(box.checked);
      if (checked) done += 1;
      var label = box.closest('.watch-check-item');
      if (label) label.classList.toggle('is-done', checked);
    });
    if (checkProgress) {
      checkProgress.textContent = '已核对 ' + done + ' / ' + watchChecks.length;
    }
  }
  watchChecks.forEach(function (box) { box.addEventListener('change', syncChecks); });

  var debateButtons = Array.prototype.slice.call(document.querySelectorAll('[data-debate-filter]'));
  var debateGroups = Array.prototype.slice.call(document.querySelectorAll('[data-debate-group]'));
  debateButtons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      var selected = btn.getAttribute('data-debate-filter') || 'all';
      debateButtons.forEach(function (b) { b.classList.toggle('is-active', b === btn); });
      debateGroups.forEach(function (el) {
        el.hidden = selected !== 'all' && el.getAttribute('data-debate-group') !== selected;
      });
    });
  });

  var searchInput = document.querySelector('[data-source-search]');
  var typeButtons = Array.prototype.slice.call(document.querySelectorAll('[data-source-type]'));
  var sourceRows = Array.prototype.slice.call(document.querySelectorAll('[data-source-row]'));
  var emptyNotice = document.querySelector('[data-source-empty]');
  var activeType = 'all';

  function filterSources() {
    var q = searchInput ? String(searchInput.value || '').trim().toLowerCase() : '';
    var visibleCount = 0;
    sourceRows.forEach(function (row) {
      var kind = row.getAttribute('data-source-kind') || '';
      var hay = row.getAttribute('data-search') || '';
      var okType = activeType === 'all' || kind === activeType;
      var okSearch = !q || hay.indexOf(q) !== -1;
      var show = okType && okSearch;
      row.hidden = !show;
      if (show) visibleCount += 1;
    });
    if (emptyNotice) emptyNotice.hidden = visibleCount > 0 || sourceRows.length === 0;
  }

  if (searchInput) searchInput.addEventListener('input', filterSources);
  typeButtons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      activeType = btn.getAttribute('data-source-type') || 'all';
      typeButtons.forEach(function (b) { b.classList.toggle('is-active', b === btn); });
      filterSources();
    });
  });

  document.addEventListener('click', function (event) {
    var target = event.target;
    if (!target || !target.closest) return;
    var link = target.closest('[data-jump-source]');
    if (!link) return;
    var ref = link.getAttribute('data-jump-source');
    if (!ref) return;
    event.preventDefault();
    activeTab = 'sources';
    activeType = 'all';
    if (searchInput) searchInput.value = '';
    typeButtons.forEach(function (b) { b.classList.toggle('is-active', b.getAttribute('data-source-type') === 'all'); });
    filterSources();
    syncTabs();
    var row = document.getElementById('source-' + ref);
    if (row) {
      row.scrollIntoView({ behavior: 'smooth', block: 'center' });
      row.classList.add('is-highlight');
      window.setTimeout(function () { row.classList.remove('is-highlight'); }, 2200);
    }
  });

  syncTabs();
})();
`

export function renderResearchHtmlDocument(run: ResearchRunDetail, options: HtmlReportOptions = {}): string {
  const includeDebate = Boolean(options.includeDebate)
  const includeSources = Boolean(options.includeSources)
  const model = buildBriefReportModel(run)
  const knownRefs = new Set(model.sources.map((item) => item.refCode))

  const titleText = `${model.stockName}（${model.tsCode}）· FinScope 研究简报`
  const scoreColor = model.scorecard?.ratingColor ?? '#e2e8f0'
  const hardRiskColor = model.scorecard?.hardRiskTriggered === true
    ? '#f87171'
    : model.scorecard?.hardRiskTriggered === false
      ? '#34d399'
      : '#cbd5e1'

  const hasExtraTabs = includeDebate || includeSources
  const tabs: Array<{ id: string; label: string }> = [
    { id: 'summary', label: '核心研报' },
  ]
  if (includeDebate) tabs.push({ id: 'debate', label: '多空交锋与分析师' })
  if (includeSources) tabs.push({ id: 'sources', label: `证据溯源库（${model.sources.length}）` })

  const exportEditionLabel = includeDebate && includeSources
    ? '完整版（含辩论与溯源）'
    : includeDebate
      ? '研报 + 辩论过程'
      : includeSources
        ? '研报 + 证据溯源'
        : '精简阅读版'

  const hasScenariosOrChecklist = model.executive.scenarios.length > 0 || model.executive.watchChecklist.length > 0
  const navHtml = hasExtraTabs
    ? `
    <nav class="nav-bar" aria-label="研报视图切换">
      <div class="tabs" role="tablist">
        ${tabs
          .map(
            (tab, idx) =>
              `<button type="button" role="tab" class="tab-btn${idx === 0 ? ' is-active' : ''}" data-tab-target="${tab.id}">${escapeHtml(tab.label)}</button>`,
          )
          .join('')}
      </div>
      <button type="button" class="mode-btn" data-expand-all="true">展开全部章节</button>
    </nav>
    `
    : `
    <nav class="nav-bar" aria-label="研报章节导航">
      <div class="tabs">
        <a class="tab-link" href="#sec-thesis">01 核心研判</a>
        <a class="tab-link" href="#sec-balance">02 看点与风险</a>
        ${hasScenariosOrChecklist ? '<a class="tab-link" href="#sec-scenarios">03 情景与清单</a>' : ''}
        <a class="tab-link" href="#sec-quant">${hasScenariosOrChecklist ? '04' : '03'} 量化画像</a>
      </div>
      <span class="mut" style="font-size:12px">精简版 · 可按需导出辩论与溯源</span>
    </nav>
    `

  return `<!doctype html>
<html lang="zh-CN" data-theme="light">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>${escapeHtml(titleText)}</title>
  <style>${REPORT_CSS}</style>
</head>
<body>
  <div class="wrap">
    <header class="head">
      <div class="head__top">
        <div class="head__kicker">FINSCOPE · 研究简报 · ${escapeHtml(model.createdAtText)} · ${escapeHtml(model.modelName)} · ${escapeHtml(exportEditionLabel)}</div>
        <div class="head__tools">
          <span class="verdict-pill">${escapeHtml(model.executive.verdictTag)}</span>
          <button type="button" class="theme-btn" data-toggle-theme="true">切换深色</button>
        </div>
      </div>
      <div class="head__title-row">
        <h1>${escapeHtml(model.stockName)}</h1>
        <span class="head__code num-r">${escapeHtml(model.tsCode)}</span>
      </div>
      <p class="head__headline">${escapeHtml(model.executive.headline)}</p>
      <div class="head__nums">
        <div>确定性评分<b style="color:${escapeHtml(scoreColor)}">${escapeHtml(model.scorecard ? model.scorecard.scoreText : '未覆盖')}</b></div>
        <div>综合评级<b>${escapeHtml(model.scorecard ? model.scorecard.ratingLabel : '未覆盖')}</b></div>
        <div>数据覆盖率<b>${escapeHtml(model.scorecard ? model.scorecard.coverageText : '未覆盖')}</b></div>
        <div>硬风险核查<b style="color:${hardRiskColor}">${escapeHtml(model.scorecard ? model.scorecard.hardRiskLabel : '未覆盖')}</b></div>
        <div>研究风险<b>${escapeHtml(model.riskShortLabel)}</b></div>
        <div>已保存结论证据覆盖率<b>${model.evidenceCompletenessPct}%</b></div>
        ${model.debateIntegrity.isAdversarial ? `<div>多空辩论完整性<b style="color:${model.debateIntegrity.statusTone === 'positive' ? '#34d399' : '#fbbf24'};font-size:14px;padding-top:3px">${escapeHtml(model.debateIntegrity.statusLabel)}</b></div>` : ''}
        <div>评分策略<b style="font-size:14px;padding-top:3px">${escapeHtml(model.scorecard ? model.scorecard.styleLabel : '历史归档')}</b></div>
      </div>
    </header>

    ${navHtml}

    <main>
      <section class="panel" data-tab-panel="summary">
        ${renderExecutivePanel(model, knownRefs, includeSources)}
      </section>

      ${includeDebate ? `<section class="panel" data-tab-panel="debate" hidden>${renderDebatePanel(model, knownRefs, includeSources)}</section>` : ''}

      ${includeSources ? `<section class="panel" data-tab-panel="sources" hidden>${renderSourcesPanel(model)}</section>` : ''}
    </main>

    <footer>
      <div>${escapeHtml(model.disclaimer)}</div>
      <div class="num-r">FinScope 归档编号 ${escapeHtml(model.runId)} · 快照生成于 ${escapeHtml(model.generatedAtText)}</div>
    </footer>
  </div>
  <script>${REPORT_SCRIPT}</script>
</body>
</html>`
}

export function downloadResearchHtml(
  run: ResearchRunDetail,
  options: HtmlReportOptions = {},
  environment: HtmlDownloadEnvironment = defaultDownloadEnvironment,
): string {
  const html = renderResearchHtmlDocument(run, { ...options, embeddedPreview: false })
  const filename = safeReportFilename(run, options)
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
