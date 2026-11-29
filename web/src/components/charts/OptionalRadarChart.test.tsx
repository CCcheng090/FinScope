import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { OptionalRadarChart } from './OptionalRadarChart'

describe('OptionalRadarChart', () => {
  it('renders all five auditable axes instead of dropping uncovered dimensions', () => {
    render(<OptionalRadarChart data={{
      state: 'partial',
      items: [
        { key: 'hard_risk', name: '硬风险', value: 10, state: 'available', summary: '已核查', source_ids: ['st-1'] },
        { key: 'earnings', name: '业绩风险', value: null, state: 'not_covered', summary: '数据不足', source_ids: [] },
        { key: 'financial', name: '财务健康', value: 20, state: 'available', summary: '财务数据', source_ids: ['financial-1'] },
        { key: 'market', name: '市场波动', value: 30, state: 'available', summary: '日线数据', source_ids: ['daily-1'] },
        { key: 'announcement', name: '公告事件', value: 10, state: 'available', summary: '公告核查', source_ids: ['announcement-1'] },
      ],
    }} />)

    expect(screen.getByText('风险雷达部分未覆盖')).toBeInTheDocument()
    expect(screen.getByText(/业绩风险：数据不足/)).toBeInTheDocument()
  })
})
