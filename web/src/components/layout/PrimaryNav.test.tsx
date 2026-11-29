import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'

import { PrimaryNav } from './PrimaryNav'

describe('PrimaryNav', () => {
  it('uses the product navigation destinations and keeps only real destinations visible', () => {
    render(<MemoryRouter><PrimaryNav /></MemoryRouter>)

    expect(screen.getByRole('link', { name: '今日候选' })).toHaveAttribute('href', '/candidates')
    expect(screen.getByRole('link', { name: '自选股' })).toHaveAttribute('href', '/watchlist')
    expect(screen.getByRole('link', { name: '研究简报' })).toHaveAttribute('href', '/briefs')
    expect(screen.getByRole('link', { name: '通知中心' })).toHaveAttribute('href', '/notifications')
    expect(screen.getByRole('link', { name: '系统设置' })).toHaveAttribute('href', '/settings')
    expect(screen.queryByText('待接入')).not.toBeInTheDocument()
  })
})
