import { Alert, Card, Empty, Space, Tag, Typography } from 'antd'
import { useMemo } from 'react'

import { evaluateDebateIntegrity, presentAssessmentOutcomeNotice } from '../../features/research/debateIntegrity'
import type { Assessment, ClaimEvidence, DebateRelation, DebateVerdict, DebateVerdictOutcome } from '../../types/api'

const relationMeta: Record<DebateRelation, { label: string; color: string }> = {
  open: { label: '独立立论', color: 'blue' },
  rebut: { label: '交叉反驳', color: 'volcano' },
  defend: { label: '正面辩护', color: 'purple' },
  concede: { label: '承认边界', color: 'gold' },
  synthesize: { label: '综合裁决', color: 'geekblue' },
}

const verdictMeta: Record<DebateVerdictOutcome, { label: string; color: string }> = {
  bull_stronger: { label: '多头证据更强', color: 'red' },
  bear_stronger: { label: '空头证据更强', color: 'green' },
  balanced: { label: '多空势均力敌', color: 'blue' },
  insufficient_evidence: { label: '证据不足待核验', color: 'gold' },
}

function roundTitle(round: number): string {
  if (round === 1) return 'Round 1 · 并行独立立论'
  if (round === 2) return 'Round 2 · 交叉质询与正面回应'
  return `Round ${round} · 深度再反驳`
}

function ClaimItem({
  item,
  claimLookup,
}: {
  item: ClaimEvidence
  claimLookup: Map<string, string>
}) {
  const rel = item.relation ? relationMeta[item.relation] : null
  const targets = item.target_claim_ids ?? []
  return (
    <div className="debate-claim-card">
      <div className="debate-claim-card__header">
        <Space wrap size={6}>
          {item.claim_id ? <Tag className="numeric">{item.claim_id}</Tag> : null}
          {rel ? <Tag color={rel.color}>{rel.label}</Tag> : null}
          {targets.map((targetId) => (
            <Tag key={targetId} color="default" className="debate-target-chip numeric">
              针对 {targetId}
            </Tag>
          ))}
        </Space>
        <Typography.Text type="secondary" className="numeric">
          证据 {item.evidence_ids.length} 条
        </Typography.Text>
      </div>

      {targets.length > 0 ? (
        <div className="debate-target-preview">
          {targets.map((targetId) => {
            const text = claimLookup.get(targetId)
            return text ? (
              <Typography.Text key={targetId} type="secondary" className="debate-target-preview__line">
                回应对象（{targetId}）：{text}
              </Typography.Text>
            ) : null
          })}
        </div>
      ) : null}

      <Typography.Paragraph className="debate-claim-card__body">{item.claim}</Typography.Paragraph>

      {item.invalidation_condition ? (
        <div className="debate-invalidation">
          <Typography.Text type="secondary">失效 / 证伪条件：{item.invalidation_condition}</Typography.Text>
        </div>
      ) : null}
    </div>
  )
}

function SideColumn({
  side,
  assessment,
  claimLookup,
}: {
  side: 'bull' | 'bear'
  assessment: Assessment | undefined
  claimLookup: Map<string, string>
}) {
  const isBull = side === 'bull'
  return (
    <div className={`debate-side-card debate-side-card--${side}`}>
      <div className="debate-side-card__head">
        <Tag color={isBull ? 'red' : 'green'}>{isBull ? 'Bull · 多头阵营' : 'Bear · 空头风控'}</Tag>
        {assessment ? (
          <Typography.Text type="secondary" className="numeric">
            置信度 {Math.round(assessment.confidence * 100)}%
          </Typography.Text>
        ) : null}
      </div>

      {!assessment ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={isBull ? '本轮无多头发言' : '本轮无空头发言'} />
      ) : (
        <>
          <Typography.Paragraph className="debate-side-card__summary">{assessment.summary}</Typography.Paragraph>
          {assessment.claim_evidence && assessment.claim_evidence.length > 0 ? (
            <div className="debate-claim-list">
              {assessment.claim_evidence.map((item, idx) => (
                <ClaimItem key={item.claim_id ?? `${side}-${idx}`} item={item} claimLookup={claimLookup} />
              ))}
            </div>
          ) : (
            <Typography.Text type="secondary">
              {presentAssessmentOutcomeNotice(assessment) ?? '本轮未形成可验证论点（已披露数据缺口）。'}
            </Typography.Text>
          )}
          {assessment.uncertainties.length > 0 ? (
            <Typography.Paragraph type="secondary" className="debate-side-card__gaps">
              边界与缺口：{assessment.uncertainties.join('；')}
            </Typography.Paragraph>
          ) : null}
        </>
      )}
    </div>
  )
}

export function DebateTheater({
  assessments,
  verdict,
}: {
  assessments: Assessment[]
  verdict?: DebateVerdict | null
}) {
  const claimLookup = useMemo(() => {
    const map = new Map<string, string>()
    for (const assessment of assessments) {
      for (const item of assessment.claim_evidence ?? []) {
        if (item.claim_id) map.set(item.claim_id, item.claim)
      }
    }
    return map
  }, [assessments])

  const rounds = useMemo(() => {
    const map = new Map<number, { bull?: Assessment; bear?: Assessment }>()
    for (const assessment of assessments) {
      if (assessment.agent_name !== 'bull_researcher' && assessment.agent_name !== 'bear_researcher') {
        continue
      }
      const r = assessment.debate_round ?? 1
      const bucket = map.get(r) ?? {}
      if (assessment.agent_name === 'bull_researcher') bucket.bull = assessment
      else bucket.bear = assessment
      map.set(r, bucket)
    }
    return Array.from(map.entries()).sort((a, b) => a[0] - b[0])
  }, [assessments])

  const integrity = useMemo(
    () => evaluateDebateIntegrity(assessments, verdict),
    [assessments, verdict],
  )

  const stoppedTagColor = integrity.stoppedReasonTone === 'positive'
    ? 'green'
    : integrity.stoppedReasonTone === 'warning'
      ? 'gold'
      : 'default'

  const consensusPoints = integrity.allowConsensus ? (verdict?.consensus_points ?? []) : []

  return (
    <section className="debate-theater" aria-label="多空对抗辩论剧场">
      {integrity.bannerMessage ? (
        <Alert
          type="warning"
          showIcon
          title={integrity.status === 'unknown' ? '历史记录无法确认双边完整性' : '双边辩论完整性提示'}
          description={integrity.bannerMessage}
          style={{ marginBottom: 14 }}
        />
      ) : null}

      {verdict ? (
        <Card
          className="debate-verdict-card"
          title="裁判分议题裁决"
          extra={
            <Space size={6} wrap>
              <Tag color="geekblue" className="numeric">
                {integrity.debateComplete === false
                  ? `执行 ${verdict.rounds_completed} 轮 · 完整 ${integrity.lastCompleteRound} 轮`
                  : `完成 ${verdict.rounds_completed} 轮交锋`}
              </Tag>
              <Tag color={stoppedTagColor}>
                {integrity.stoppedReasonLabel}
              </Tag>
            </Space>
          }
        >
          {consensusPoints.length > 0 ? (
            <div className="debate-verdict-section">
              <Typography.Text strong>多空共识</Typography.Text>
              <ul className="debate-verdict-list">
                {consensusPoints.map((point) => <li key={point}>{point}</li>)}
              </ul>
            </div>
          ) : null}

          {integrity.issues.length > 0 ? (
            <div className="debate-issues-grid">
              {integrity.issues.map((issue, idx) => {
                const outcome = verdictMeta[issue.verdict]
                return (
                  <article key={`${issue.topic}-${idx}`} className="debate-issue-card">
                    <div className="debate-issue-card__head">
                      <Typography.Text strong className="debate-issue-card__topic">{issue.topic}</Typography.Text>
                      <Tag color={outcome.color}>{outcome.label}</Tag>
                    </div>
                    <Typography.Paragraph className="debate-issue-card__assessment">
                      {issue.evidence_assessment}
                    </Typography.Paragraph>
                    <Typography.Text type="secondary" className="debate-issue-card__cond">
                      打破分歧条件：{issue.resolution_condition}
                    </Typography.Text>
                    <Space wrap size={4} className="debate-issue-card__refs">
                      {issue.bull_claim_ids.map((id) => <Tag key={id} color="red" className="numeric">{id}</Tag>)}
                      {issue.bear_claim_ids.map((id) => <Tag key={id} color="green" className="numeric">{id}</Tag>)}
                    </Space>
                  </article>
                )
              })}
            </div>
          ) : null}

          {verdict.key_watch_triggers.length > 0 ? (
            <div className="debate-verdict-section">
              <Typography.Text strong>未来 20 交易日关键验证信号</Typography.Text>
              <Space wrap size={8} style={{ marginTop: 8 }}>
                {verdict.key_watch_triggers.map((trigger) => (
                  <Tag key={trigger} color="blue">{trigger}</Tag>
                ))}
              </Space>
            </div>
          ) : null}
        </Card>
      ) : null}

      <div className="debate-rounds-stack">
        {rounds.map(([roundNumber, pair]) => (
          <Card
            key={roundNumber}
            className="debate-round-block"
            title={roundTitle(roundNumber)}
            extra={
              <Tag color={roundNumber === 1 ? 'blue' : 'purple'}>
                {roundNumber === 1 ? '平行独立立论' : '点名交叉质询'}
              </Tag>
            }
          >
            <div className="research-brief__grid-2">
              <SideColumn side="bull" assessment={pair.bull} claimLookup={claimLookup} />
              <SideColumn side="bear" assessment={pair.bear} claimLookup={claimLookup} />
            </div>
          </Card>
        ))}
      </div>
    </section>
  )
}
