import { describe, expect, it } from 'vitest'

import { cacheAuditLabel, provenanceAuditLabel, sourceAuditSummary } from './sourceAuditSummary'

describe('source audit summary', () => {
  it('turns repetitive provider states into a concise Chinese summary', () => {
    expect(sourceAuditSummary([
      { availability: 'available' },
      { availability: 'available' },
      { availability: 'empty' },
      { availability: 'unavailable' },
    ])).toBe('2 项来源可用，1 项未返回数据，1 项来源暂不可用')
  })

  it('uses Chinese labels for provenance and cache states', () => {
    expect(provenanceAuditLabel('complete')).toBe('来源完整')
    expect(provenanceAuditLabel('partial')).toBe('来源部分完整')
    expect(cacheAuditLabel('available')).toBe('缓存可用')
  })

  it('keeps an unfamiliar provider state explicit instead of dropping it', () => {
    expect(sourceAuditSummary([{ availability: 'future_provider_state' }])).toBe('1 项状态待核查')
  })
})
