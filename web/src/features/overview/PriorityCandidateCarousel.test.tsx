import { act, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter, Route, Routes } from 'react-router-dom'

import { PriorityCandidateCarousel } from './PriorityCandidateCarousel'
import type { OverviewCandidate } from '../../types/api'

const candidates: OverviewCandidate[] = Array.from({ length: 3 }, (_, index) => ({
  ts_code: `60000${index}.SH`,
  name: `候选 ${index + 1}`,
  rating: '适度关注',
  score: 70 - index,
  coverage_rate: 1,
  hard_risk_triggered: false,
  risk_penalty: 0,
  risk_status: { label: '未发现已验证硬风险熔断', tone: 'positive', qualified_wording: '已核查。' },
  reason: '测试候选',
  as_of: '2026-07-27T09:00:00',
  data_gaps: [],
}))

type FrameCallback = (timestamp: number) => void
let frames = new Map<number, FrameCallback>()
let nextFrameId = 1
let clientWidth = 240
let scrollWidth = 840

function renderCarousel() {
  render(<MemoryRouter><PriorityCandidateCarousel candidates={candidates} csi300Status="尚未接通" /></MemoryRouter>)
  const rail = screen.getByLabelText('优先研究候选列表')
  return rail
}

function runNextFrame(timestamp: number) {
  const next = frames.entries().next().value as [number, FrameCallback] | undefined
  if (!next) throw new Error('Expected an animation frame to be scheduled')
  frames.delete(next[0])
  act(() => next[1](timestamp))
}

beforeEach(() => {
  frames = new Map()
  nextFrameId = 1
  clientWidth = 240
  scrollWidth = 840
  vi.spyOn(window, 'requestAnimationFrame').mockImplementation((callback) => {
    const id = nextFrameId++
    frames.set(id, callback)
    return id
  })
  vi.spyOn(window, 'cancelAnimationFrame').mockImplementation((id) => {
    frames.delete(id)
  })
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => clientWidth)
  vi.spyOn(HTMLElement.prototype, 'scrollWidth', 'get').mockImplementation(() => scrollWidth)
  vi.spyOn(window, 'matchMedia').mockImplementation((query) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: () => undefined,
    removeListener: () => undefined,
    addEventListener: () => undefined,
    removeEventListener: () => undefined,
    dispatchEvent: () => false,
  }))
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('PriorityCandidateCarousel', () => {
  it('automatically moves an overflowing rail at a low speed', () => {
    const rail = renderCarousel()

    runNextFrame(0)
    runNextFrame(1_000)

    expect(rail.scrollLeft).toBeGreaterThanOrEqual(24)
    expect(rail.scrollLeft).toBeLessThanOrEqual(32)
  })

  it('labels a verified connected universe as CSI 300 candidates', () => {
    render(<MemoryRouter><PriorityCandidateCarousel candidates={candidates} csi300Status="已接入，缓存覆盖 6/300" scope="csi300" /></MemoryRouter>)

    expect(screen.getByRole('heading', { name: '沪深 300 · 优先研究候选' })).toBeVisible()
  })

  it('keeps CSI 300 identity when its latest source refresh is unavailable', () => {
    render(<MemoryRouter><PriorityCandidateCarousel candidates={candidates} csi300Status="来源不可用" scope="csi300" /></MemoryRouter>)

    expect(screen.getByRole('heading', { name: '沪深 300 · 优先研究候选' })).toBeVisible()
    expect(screen.queryByRole('heading', { name: '自选股 · 优先研究候选' })).not.toBeInTheDocument()
  })

  it('uses scope-specific heading ids when CSI 300 and watchlist carousels share a page', () => {
    render(
      <MemoryRouter>
        <PriorityCandidateCarousel candidates={candidates} csi300Status="已接入，缓存覆盖 6/300" scope="csi300" />
        <PriorityCandidateCarousel candidates={candidates} csi300Status="已接入，缓存覆盖 6/300" scope="watchlist" />
      </MemoryRouter>,
    )

    const csiHeading = screen.getByRole('heading', { name: '沪深 300 · 优先研究候选' })
    const watchlistHeading = screen.getByRole('heading', { name: '自选股 · 优先研究候选' })
    const csiRegion = screen.getByRole('region', { name: '沪深 300 · 优先研究候选' })
    const watchlistRegion = screen.getByRole('region', { name: '自选股 · 优先研究候选' })

    expect(csiHeading).toHaveAttribute('id', 'priority-candidate-carousel-title-csi300')
    expect(watchlistHeading).toHaveAttribute('id', 'priority-candidate-carousel-title-watchlist')
    expect(csiRegion).toHaveAttribute('aria-labelledby', 'priority-candidate-carousel-title-csi300')
    expect(watchlistRegion).toHaveAttribute('aria-labelledby', 'priority-candidate-carousel-title-watchlist')
  })

  it('starts autoplay after a resize makes the rail overflow', () => {
    clientWidth = 840
    scrollWidth = 840
    renderCarousel()
    expect(frames.size).toBe(0)

    clientWidth = 240
    fireEvent(window, new Event('resize'))

    expect(frames.size).toBe(1)
  })

  it('pauses while hovered and resumes after the pointer leaves', () => {
    const rail = renderCarousel()

    runNextFrame(0)
    runNextFrame(1_000)
    const movedScrollLeft = rail.scrollLeft
    fireEvent.pointerEnter(screen.getByRole('region', { name: '自选股 · 优先研究候选' }))

    expect(rail.scrollLeft).toBe(movedScrollLeft)
    expect(frames.size).toBe(0)

    fireEvent.pointerLeave(screen.getByRole('region', { name: '自选股 · 优先研究候选' }))
    runNextFrame(3_000)
    runNextFrame(4_000)

    expect(rail.scrollLeft).toBeGreaterThan(movedScrollLeft)
  })

  it('pauses while keyboard focus remains inside the carousel', () => {
    renderCarousel()
    const rightButton = screen.getByRole('button', { name: '向右滚动候选' })

    fireEvent.focus(rightButton)

    expect(frames.size).toBe(0)

    fireEvent.blur(rightButton, { relatedTarget: document.body })

    expect(frames.size).toBe(1)
  })

  it('lets a user pause and resume the automatic scrolling explicitly', () => {
    renderCarousel()
    const control = screen.getByRole('button', { name: '暂停自动滚动' })

    fireEvent.click(control)

    expect(control).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: '继续自动滚动' })).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(screen.getByRole('button', { name: '继续自动滚动' }))

    expect(screen.getByRole('button', { name: '暂停自动滚动' })).toHaveAttribute('aria-pressed', 'false')
  })

  it('does not autoplay under reduced-motion while keeping the pause control disabled', () => {
    vi.spyOn(window, 'matchMedia').mockReturnValue({
      matches: true,
      media: '(prefers-reduced-motion: reduce)',
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    })

    const rail = renderCarousel()
    Object.defineProperties(rail, {
      clientWidth: { configurable: true, value: 240 },
      scrollWidth: { configurable: true, value: 840 },
    })

    expect(frames.size).toBe(0)
    expect(screen.getByRole('button', { name: '暂停自动滚动' })).toBeDisabled()
    expect(rail.scrollLeft).toBe(0)
  })

  it('uses immediate manual scrolling under reduced-motion', () => {
    vi.spyOn(window, 'matchMedia').mockReturnValue({
      matches: true,
      media: '(prefers-reduced-motion: reduce)',
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    })
    const rail = renderCarousel()
    const scrollBy = vi.fn()
    Object.defineProperty(rail, 'scrollBy', { configurable: true, value: scrollBy })

    fireEvent.click(screen.getByRole('button', { name: '向右滚动候选' }))

    expect(scrollBy).toHaveBeenCalledWith({ left: 360, behavior: 'auto' })
  })

  it('prevents link navigation after a horizontal drag', () => {
    render(
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route path="/" element={<PriorityCandidateCarousel candidates={candidates} csi300Status="尚未接通" />} />
          <Route path="/workbench/:tsCode" element={<p>已进入股票详情</p>} />
        </Routes>
      </MemoryRouter>,
    )
    const rail = screen.getByLabelText('优先研究候选列表')
    const link = screen.getByRole('link', { name: /候选 1/ })

    const dispatchPointer = (type: string, clientX: number, clientY: number) => {
      const event = new MouseEvent(type, { bubbles: true, cancelable: true, button: 0, clientX, clientY })
      Object.defineProperties(event, {
        pointerType: { value: 'mouse' },
        pointerId: { value: 1 },
      })
      fireEvent(rail, event)
    }

    dispatchPointer('pointerdown', 180, 20)
    dispatchPointer('pointermove', 120, 22)
    dispatchPointer('pointerup', 120, 22)
    fireEvent.click(link)

    expect(screen.queryByText('已进入股票详情')).not.toBeInTheDocument()
  })

  it('leaves vertical wheel scrolling available at the horizontal boundary', () => {
    const rail = renderCarousel()
    rail.scrollLeft = 600
    const wheelEvent = new WheelEvent('wheel', { bubbles: true, cancelable: true })
    Object.defineProperties(wheelEvent, {
      deltaX: { value: 0 },
      deltaY: { value: 48 },
    })

    fireEvent(rail, wheelEvent)

    expect(rail.scrollLeft).toBe(600)
    expect(wheelEvent.defaultPrevented).toBe(false)
  })
})
