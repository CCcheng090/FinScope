import { describe, expect, it } from 'vitest'
import { formatSoftRiskCoverage } from './softRiskPresentation'

describe('formatSoftRiskCoverage', () => {
  it('uses concise Chinese labels for cached soft-risk coverage', () => {
    expect(formatSoftRiskCoverage({
      state: '部分已核查',
      items: [
        { name: '股权质押', state: '已核查' },
        { name: '股东变动', state: '未覆盖' },
      ],
    })).toBe('部分已核查：股权质押已核查；股东变动未覆盖')
  })

  it('does not infer coverage when the backend did not return the field', () => {
    expect(formatSoftRiskCoverage(undefined)).toBe('未覆盖')
  })
})
