export type AttentionRatingTone = 'avoid' | 'watch' | 'attention' | 'strong' | 'uncovered'

export interface AttentionRatingSegment {
  label: string
  rangeLabel: string
  startScore: number
  endScore: number
  color: string
  tone: Exclude<AttentionRatingTone, 'uncovered'>
  needleScore: number
}

export interface AttentionRatingPresentation {
  label: string
  tone: AttentionRatingTone
  color: string
  needleAngle: number
}

/**
 * Visual metadata only. The backend remains the sole source of the rating,
 * including any coverage or hard-risk cap applied to the deterministic score.
 */
export const attentionRatingSegments: AttentionRatingSegment[] = [
  { label: '谨慎规避', rangeLabel: '0–39 分', startScore: 0, endScore: 39, color: '#D65A67', tone: 'avoid', needleScore: 19.5 },
  { label: '观望', rangeLabel: '40–59 分', startScore: 40, endScore: 59, color: '#D89B2B', tone: 'watch', needleScore: 49.5 },
  { label: '适度关注', rangeLabel: '60–79 分', startScore: 60, endScore: 79, color: '#5876D8', tone: 'attention', needleScore: 69.5 },
  { label: '强烈关注', rangeLabel: '80–100 分', startScore: 80, endScore: 100, color: '#2F9B83', tone: 'strong', needleScore: 90 },
]

const uncovered = { label: '评级未覆盖', tone: 'uncovered' as const, color: '#64748B' }

function scoreToNeedleAngle(score: number) {
  const constrained = Math.max(0, Math.min(100, score))
  return 180 - constrained * 1.8
}

export function attentionRatingPresentation(rating: unknown, score: number | undefined): AttentionRatingPresentation {
  const label = typeof rating === 'string' ? rating.trim() : ''
  const segment = attentionRatingSegments.find((item) => item.label === label)

  if (!segment) {
    return {
      ...uncovered,
      label: label || uncovered.label,
      needleAngle: scoreToNeedleAngle(Number.isFinite(score) ? score! : 50),
    }
  }

  return {
    label: segment.label,
    tone: segment.tone,
    color: segment.color,
    // The pointer follows the backend rating rather than recalculating a rating
    // from score. This keeps a risk- or coverage-capped rating visually honest.
    needleAngle: scoreToNeedleAngle(segment.needleScore),
  }
}
