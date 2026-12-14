import type { CSSProperties } from 'react'

import { attentionRatingPresentation, attentionRatingSegments } from './attentionRatingPresentation'

function pointForScore(score: number, radius = 68) {
  const radians = Math.PI - (Math.PI * score) / 100
  return {
    x: 100 + radius * Math.cos(radians),
    y: 90 - radius * Math.sin(radians),
  }
}

function segmentArc(startScore: number, endScore: number) {
  const start = pointForScore(startScore)
  const end = pointForScore(endScore)
  const largeArc = endScore - startScore > 50 ? 1 : 0
  return `M ${start.x} ${start.y} A 68 68 0 ${largeArc} 1 ${end.x} ${end.y}`
}

export function AttentionRatingGauge({ rating, score }: { rating: unknown; score: number | undefined }) {
  const presentation = attentionRatingPresentation(rating, score)
  const needleRotation = 90 - presentation.needleAngle
  const activeSegmentLabel = presentation.segmentLabel ?? presentation.label

  return (
    <figure className="attention-rating-gauge" style={{ '--rating-color': presentation.color } as CSSProperties}>
      <svg viewBox="0 0 200 116" role="img" aria-label="关注等级仪表盘">
        <path className="attention-rating-gauge__track" d={segmentArc(0, 100)} />
        {attentionRatingSegments.map((segment) => (
          <path
            key={segment.label}
            className={`attention-rating-gauge__segment ${segment.label === activeSegmentLabel ? 'is-current' : ''}`}
            d={segmentArc(segment.arcStart + 1.0, segment.arcEnd - 1.0)}
            stroke={segment.color}
            aria-label={`${segment.label}，${segment.rangeLabel}`}
            tabIndex={0}
          >
            <title>{`${segment.label} · ${segment.rangeLabel}`}</title>
          </path>
        ))}
        <g className="attention-rating-gauge__needle" transform={`rotate(${needleRotation} 100 90)`} aria-hidden="true">
          <line x1="100" y1="92" x2="100" y2="31" />
          <circle cx="100" cy="90" r="6" />
        </g>
      </svg>
      <figcaption>
        <span>当前评级</span>
        <strong>{presentation.label}</strong>
      </figcaption>
    </figure>
  )
}
