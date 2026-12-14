import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { PrimaryNav } from './PrimaryNav'

describe('PrimaryNav', () => {
  it('uses the product navigation destinations with Research Workbench instead of Watchlist', () => {
    render(<MemoryRouter><PrimaryNav /></MemoryRouter>)

    expect(screen.getByRole('link', { name: '今日候选' })).toHaveAttribute('href', '/candidates')
    expect(screen.getByRole('link', { name: '研究工作台' })).toHaveAttribute('href', '/workbench')
    expect(screen.queryByRole('link', { name: '自选股' })).not.toBeInTheDocument()
    expect(screen.getByRole('link', { name: '研究简报' })).toHaveAttribute('href', '/briefs')
    expect(screen.getByRole('link', { name: '通知中心' })).toHaveAttribute('href', '/notifications')
    expect(screen.getByRole('link', { name: '系统设置' })).toHaveAttribute('href', '/settings')
    expect(screen.queryByText('待接入')).not.toBeInTheDocument()
  })
})
