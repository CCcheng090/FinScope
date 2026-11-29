import { describe, expect, it } from 'vitest'

import { compactIndustryName, marketRankingColumnLabel, rankingColumnsFor } from './marketRankingPresentation'

describe('market ranking presentation', () => {
  it('normalizes verified industry text to a concise five-character-or-shorter label', () => {
    expect(compactIndustryName('C39计算机、通信和其他电子设备制造业')).toBe('通信设备')
    expect(compactIndustryName('C37铁路、船舶、航空航天和其他运输设备制造业')).toBe('航空航天')
    expect(compactIndustryName('C15酒、饮料和精制茶制造业')).toBe('食品饮料')
    expect(compactIndustryName('D44电力、热力生产和供应业')).toBe('电力热力')
    expect(compactIndustryName('C26化学原料和化学制品制造业')).toBe('化工原料')
    expect(compactIndustryName('E48土木工程建筑业')).toBe('土木工程')
    expect(compactIndustryName('C32有色金属冶炼和压延加工业')).toBe('有色冶炼')
    expect(compactIndustryName(null)).toBe('--')
    expect(compactIndustryName('Z99超长行业名称用于验证截断')).toBe('超长行业名称用于验证截断')
  })

  it('uses the requested column order for every ranking tab', () => {
    expect(rankingColumnsFor('gainers')).toEqual(['rank', 'stock', 'industry', 'latest_price', 'change_percent', 'volume', 'amount', 'action'])
    expect(rankingColumnsFor('losers')).toEqual(['rank', 'stock', 'industry', 'latest_price', 'change_percent', 'volume', 'amount', 'action'])
    expect(rankingColumnsFor('volume')).toEqual(['rank', 'stock', 'industry', 'latest_price', 'volume', 'amount', 'change_percent', 'action'])
    expect(rankingColumnsFor('amount')).toEqual(['rank', 'stock', 'industry', 'latest_price', 'amount', 'volume', 'change_percent', 'action'])
    expect(marketRankingColumnLabel('gainers', 'change_percent')).toBe('涨幅')
    expect(marketRankingColumnLabel('losers', 'change_percent')).toBe('跌幅')
    expect(marketRankingColumnLabel('volume', 'change_percent')).toBe('涨跌幅')
  })
})
