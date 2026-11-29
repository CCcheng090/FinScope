import { useEffect, useRef, useState, type FocusEvent, type PointerEvent as ReactPointerEvent, type WheelEvent } from 'react'
import { CaretRightOutlined, LeftOutlined, PauseOutlined, RightOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'

import type { OverviewCandidate } from '../../types/api'
import { presentCandidateGap } from './candidatePresentation'

interface PriorityCandidateCarouselProps {
  candidates: OverviewCandidate[]
  csi300Status: string
  scope?: 'watchlist' | 'csi300'
}

const autoScrollPixelsPerMillisecond = 28 / 1_000

interface DragState {
  pointerId: number
  startX: number
  startY: number
  startScrollLeft: number
  horizontal: boolean | null
}

function formatCoverage(value: number) {
  return `${Math.round(value * 100)}%`
}

export function PriorityCandidateCarousel({ candidates, scope = 'watchlist' }: PriorityCandidateCarouselProps) {
  const railRef = useRef<HTMLDivElement>(null)
  const directionRef = useRef<1 | -1>(1)
  const dragRef = useRef<DragState | null>(null)
  const suppressNextClickRef = useRef(false)
  const [prefersReducedMotion, setPrefersReducedMotion] = useState(() => window.matchMedia('(prefers-reduced-motion: reduce)').matches)
  const [manuallyPaused, setManuallyPaused] = useState(false)
  const [pointerPaused, setPointerPaused] = useState(false)
  const [focusPaused, setFocusPaused] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [layoutRevision, setLayoutRevision] = useState(0)

  const displayedCandidates = candidates.slice(0, 10)
  const title = scope === 'csi300' ? '沪深 300 · 优先研究候选' : '自选股 · 优先研究候选'
  const titleId = `priority-candidate-carousel-title-${scope}`
  const autoplayPaused = manuallyPaused || pointerPaused || focusPaused || dragging
  const scrollRail = (direction: 1 | -1) => railRef.current?.scrollBy({
    left: direction * 360,
    behavior: prefersReducedMotion ? 'auto' : 'smooth',
  })

  useEffect(() => {
    const mediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
    const syncPreference = () => setPrefersReducedMotion(mediaQuery.matches)
    mediaQuery.addEventListener?.('change', syncPreference)
    return () => mediaQuery.removeEventListener?.('change', syncPreference)
  }, [])

  useEffect(() => {
    const handleResize = () => setLayoutRevision((revision) => revision + 1)
    window.addEventListener('resize', handleResize)
    return () => window.removeEventListener('resize', handleResize)
  }, [])

  useEffect(() => {
    if (prefersReducedMotion || autoplayPaused) return

    const rail = railRef.current
    if (!rail || rail.scrollWidth <= rail.clientWidth) return

    let animationFrameId = 0
    let previousTimestamp: number | undefined
    const moveRail = (timestamp: number) => {
      const currentRail = railRef.current
      if (!currentRail || currentRail.scrollWidth <= currentRail.clientWidth) return

      if (previousTimestamp !== undefined) {
        const maxScrollLeft = Math.max(0, currentRail.scrollWidth - currentRail.clientWidth)
        const distance = (timestamp - previousTimestamp) * autoScrollPixelsPerMillisecond
        const nextScrollLeft = currentRail.scrollLeft + directionRef.current * distance

        if (nextScrollLeft >= maxScrollLeft) {
          currentRail.scrollLeft = maxScrollLeft
          directionRef.current = -1
        } else if (nextScrollLeft <= 0) {
          currentRail.scrollLeft = 0
          directionRef.current = 1
        } else {
          currentRail.scrollLeft = nextScrollLeft
        }
      }

      previousTimestamp = timestamp
      animationFrameId = window.requestAnimationFrame(moveRail)
    }

    animationFrameId = window.requestAnimationFrame(moveRail)
    return () => window.cancelAnimationFrame(animationFrameId)
  }, [autoplayPaused, prefersReducedMotion, displayedCandidates.length, layoutRevision])

  const handleWheel = (event: WheelEvent<HTMLDivElement>) => {
    const horizontalDelta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY
    const rail = event.currentTarget
    const maxScrollLeft = Math.max(0, rail.scrollWidth - rail.clientWidth)
    const nextScrollLeft = Math.min(maxScrollLeft, Math.max(0, rail.scrollLeft + horizontalDelta))

    if (horizontalDelta === 0 || nextScrollLeft === rail.scrollLeft) return

    rail.scrollLeft = nextScrollLeft
    event.preventDefault()
  }

  const stopDragging = (event?: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current
    if (drag && event?.currentTarget.hasPointerCapture?.(drag.pointerId)) event.currentTarget.releasePointerCapture(drag.pointerId)
    dragRef.current = null
    setDragging(false)
  }

  const handlePointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.pointerType !== 'mouse' || event.button !== 0) return

    suppressNextClickRef.current = false
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      startScrollLeft: event.currentTarget.scrollLeft,
      horizontal: null,
    }
    event.currentTarget.setPointerCapture?.(event.pointerId)
    setDragging(true)
  }

  const handlePointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current
    if (!drag || drag.pointerId !== event.pointerId) return

    const deltaX = event.clientX - drag.startX
    const deltaY = event.clientY - drag.startY
    if (drag.horizontal === null && Math.max(Math.abs(deltaX), Math.abs(deltaY)) >= 4) {
      drag.horizontal = Math.abs(deltaX) > Math.abs(deltaY)
      if (!drag.horizontal) stopDragging(event)
    }
    if (!drag.horizontal) return

    suppressNextClickRef.current = true
    const maxScrollLeft = Math.max(0, event.currentTarget.scrollWidth - event.currentTarget.clientWidth)
    event.currentTarget.scrollLeft = Math.min(maxScrollLeft, Math.max(0, drag.startScrollLeft - deltaX))
    event.preventDefault()
  }

  const handleBlur = (event: FocusEvent<HTMLElement>) => {
    const nextFocusedElement = event.relatedTarget
    if (!(nextFocusedElement instanceof Node) || !event.currentTarget.contains(nextFocusedElement)) setFocusPaused(false)
  }

  if (candidates.length === 0) return null

  return (
    <section
      className="priority-candidate-carousel content-panel"
      aria-labelledby={titleId}
      onPointerEnter={() => setPointerPaused(true)}
      onPointerLeave={() => {
        setPointerPaused(false)
        stopDragging()
      }}
      onFocusCapture={() => setFocusPaused(true)}
      onBlurCapture={handleBlur}
    >
      <div className="priority-candidate-carousel__heading">
        <div>
          <p className="eyebrow">PRIORITY RESEARCH</p>
          <h2 id={titleId}>{title}</h2>
          <p>研究候选 ≠ 买入推荐</p>
        </div>
        <div className="priority-candidate-carousel__controls" aria-label="候选滚动控制">
          <button
            type="button"
            className="priority-candidate-carousel__pause"
            aria-label={manuallyPaused ? '继续自动滚动' : '暂停自动滚动'}
            aria-pressed={manuallyPaused}
            disabled={prefersReducedMotion}
            onClick={() => setManuallyPaused((paused) => !paused)}
          >
            {manuallyPaused ? <CaretRightOutlined /> : <PauseOutlined />}
          </button>
          <button type="button" aria-label="向左滚动候选" onClick={() => scrollRail(-1)}><LeftOutlined /></button>
          <button type="button" aria-label="向右滚动候选" onClick={() => scrollRail(1)}><RightOutlined /></button>
        </div>
      </div>
      <div
        className={`priority-candidate-carousel__rail${dragging ? ' priority-candidate-carousel__rail--dragging' : ''}`}
        ref={railRef}
        onWheel={handleWheel}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={stopDragging}
        onPointerCancel={stopDragging}
        onClickCapture={(event) => {
          if (!suppressNextClickRef.current) return
          event.preventDefault()
          event.stopPropagation()
          suppressNextClickRef.current = false
        }}
        onDragStart={(event) => event.preventDefault()}
        tabIndex={0}
        aria-label="优先研究候选列表"
      >
        {displayedCandidates.map((candidate, index) => (
          <Link className="priority-candidate-card" key={candidate.ts_code} to={`/watchlist/${encodeURIComponent(candidate.ts_code)}`}>
            <div className="priority-candidate-card__identity">
              <span className="priority-candidate-card__rank">#{index + 1}</span>
              <span className="priority-candidate-card__score">{candidate.score} 分</span>
            </div>
            <strong>{candidate.name}</strong>
            <code>{candidate.ts_code}</code>
            <dl className="priority-candidate-card__facts">
              <div><dt>关注评级</dt><dd>{candidate.rating}</dd></div>
              <div><dt>覆盖率</dt><dd>{formatCoverage(candidate.coverage_rate)}</dd></div>
              <div><dt>风险状态</dt><dd>{candidate.risk_status.label}</dd></div>
            </dl>
            {candidate.data_gaps.length > 0 && <p className="priority-candidate-card__gap">数据缺口：{presentCandidateGap(candidate.data_gaps[0])}</p>}
          </Link>
        ))}
      </div>
    </section>
  )
}
