export type AttentionRatingTone =
  | 'strong_bear'
  | 'bear'
  | 'neutral'
  | 'bull'
  | 'strong_bull'
  | 'uncovered'

export interface AttentionRatingSegment {
  label: string
  rangeLabel: string
  startScore: number
  endScore: number
  arcStart: number
  arcEnd: number
  color: string
  tone: Exclude<AttentionRatingTone, 'uncovered'>
  needleScore: number
}

export interface AttentionRatingPresentation {
  label: string
  tone: AttentionRatingTone
  color: string
  needleAngle: number
  /** Active gauge segment label (maps legacy v2 labels onto the 5-tier A-share arc). */
  segmentLabel?: string
}

/**
 * Visual metadata only (A-share red-up / green-down palette).
 * Left dark green (强烈看空) -> light green (看空) -> gray (中立) -> light red (看多) -> right dark red (强烈看多).
 * The backend remains the sole source of the rating, including any coverage or hard-risk cap.
 */
export const attentionRatingSegments: AttentionRatingSegment[] = [
  { label: '强烈看空', rangeLabel: '0–24 分', startScore: 0, endScore: 24, arcStart: 0, arcEnd: 20, color: '#0F7B4B', tone: 'strong_bear', needleScore: 10 },
  { label: '看空', rangeLabel: '25–44 分', startScore: 25, endScore: 44, arcStart: 20, arcEnd: 40, color: '#2CB67D', tone: 'bear', needleScore: 30 },
  { label: '中立', rangeLabel: '45–54 分', startScore: 45, endScore: 54, arcStart: 40, arcEnd: 60, color: '#94A3B8', tone: 'neutral', needleScore: 50 },
  { label: '看多', rangeLabel: '55–74 分', startScore: 55, endScore: 74, arcStart: 60, arcEnd: 80, color: '#F26368', tone: 'bull', needleScore: 70 },
  { label: '强烈看多', rangeLabel: '75–100 分', startScore: 75, endScore: 100, arcStart: 80, arcEnd: 100, color: '#CF2A34', tone: 'strong_bull', needleScore: 90 },
]

const slugToLabel: Record<string, string> = {
  strong_bear: '强烈看空',
  bear: '看空',
  neutral: '中立',
  bull: '看多',
  strong_bull: '强烈看多',
  // Legacy v2 slugs preserved for historical frozen archives
  cautious_avoid: '谨慎规避',
  avoid: '谨慎规避',
  watch: '观望',
  moderate_attention: '适度关注',
  moderate: '适度关注',
  strong_attention: '强烈关注',
  strong: '强烈关注',
}

const legacyToSegmentLabel: Record<string, string> = {
  谨慎规避: '强烈看空',
  观望: '中立',
  适度关注: '看多',
  强烈关注: '强烈看多',
}

const uncovered = { label: '评级未覆盖', tone: 'uncovered' as const, color: '#64748B' }

function scoreToNeedleAngle(score: number) {
  const constrained = Math.max(0, Math.min(100, score))
  return 180 - constrained * 1.8
}

export function normalizeRatingLabel(rating: unknown): string {
  const raw = typeof rating === 'string' ? rating.trim() : ''
  if (!raw) return ''
  return slugToLabel[raw.toLowerCase()] ?? raw
}

export function attentionRatingPresentation(rating: unknown, score: number | undefined): AttentionRatingPresentation {
  const label = normalizeRatingLabel(rating)
  const direct = attentionRatingSegments.find((item) => item.label === label)
  if (direct) {
    return {
      label: direct.label,
      tone: direct.tone,
      color: direct.color,
      segmentLabel: direct.label,
      // The pointer follows the backend rating rather than recalculating from score,
      // keeping coverage-capped or hard-risk-triggered ratings visually honest.
      needleAngle: scoreToNeedleAngle(direct.needleScore),
    }
  }

  const mappedLabel = legacyToSegmentLabel[label]
  const legacySegment = mappedLabel
    ? attentionRatingSegments.find((item) => item.label === mappedLabel)
    : undefined
  if (legacySegment) {
    return {
      label,
      tone: legacySegment.tone,
      color: legacySegment.color,
      segmentLabel: legacySegment.label,
      needleAngle: scoreToNeedleAngle(legacySegment.needleScore),
    }
  }

  return {
    ...uncovered,
    label: label || uncovered.label,
    needleAngle: scoreToNeedleAngle(Number.isFinite(score) ? score! : 50),
  }
}
