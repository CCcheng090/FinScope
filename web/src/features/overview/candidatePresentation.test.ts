import { describe, expect, it } from 'vitest'

import { presentCandidateGap } from './candidatePresentation'

describe('presentCandidateGap', () => {
  it('turns persisted provider paths into concise Chinese candidate-table labels', () => {
    expect(presentCandidateGap('event/AKShare/stock_notice_report：empty')).toBe('公告与事件：未返回可用数据')
    expect(presentCandidateGap('financial/Tushare/fina_indicator+cashflow：unavailable')).toBe('财务数据：来源暂不可用')
    expect(presentCandidateGap('industry/AKShare/stock_individual_info_em：unavailable')).toBe('行业分类：来源暂不可用')
    expect(presentCandidateGap('valuation/AKShare/stock_individual_info_em：unavailable')).toBe('估值数据：来源暂不可用')
    expect(presentCandidateGap('hard_risk/Tushare/stock_basic_name：unavailable')).toBe('ST/退市核查：来源暂不可用')
  })

  it('keeps user-facing Chinese gaps intact and maps every reason clause independently', () => {
    expect(presentCandidateGap('行业分类未覆盖，无法应用基本面模板')).toBe('行业分类未覆盖，无法应用基本面模板')
    expect(presentCandidateGap('数据覆盖率限制；event/AKShare/stock_notice_report：empty')).toBe('数据覆盖率限制；公告与事件：未返回可用数据')
  })
})
