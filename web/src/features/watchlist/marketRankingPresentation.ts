import type { MarketRankingType } from '../../types/api'

export type MarketRankingColumn = 'rank' | 'stock' | 'industry' | 'latest_price' | 'change_percent' | 'volume' | 'amount' | 'action'

const columnsByRanking: Record<MarketRankingType, MarketRankingColumn[]> = {
  gainers: ['rank', 'stock', 'industry', 'latest_price', 'change_percent', 'volume', 'amount', 'action'],
  losers: ['rank', 'stock', 'industry', 'latest_price', 'change_percent', 'volume', 'amount', 'action'],
  volume: ['rank', 'stock', 'industry', 'latest_price', 'volume', 'amount', 'change_percent', 'action'],
  amount: ['rank', 'stock', 'industry', 'latest_price', 'amount', 'volume', 'change_percent', 'action'],
}

const industryAliases: Record<string, string> = {
  '计算机、通信和其他电子设备制造业': '通信设备',
  '铁路、船舶、航空航天和其他运输设备制造业': '航空航天',
  '酒、饮料和精制茶制造业': '食品饮料',
  '货币金融服务': '银行',
  '资本市场服务': '证券',
  '保险业': '保险',
}

const industryCodeAliases: Record<string, string> = {
  B09: '有色矿业',
  C26: '化工原料',
  C27: '医药制造',
  C32: '有色冶炼',
  C34: '通用设备',
  C35: '专用设备',
  C36: '汽车制造',
  C37: '航空航天',
  C39: '通信设备',
  C40: '仪器仪表',
  D44: '电力热力',
  E48: '土木工程',
  L72: '商务服务',
  N77: '环保治理',
}

export const marketRankingColumnLabels: Record<MarketRankingColumn, string> = {
  rank: '排名', stock: '股票', industry: '行业', latest_price: '最新价',
  change_percent: '涨跌幅', volume: '成交量', amount: '成交额', action: '操作',
}

export function marketRankingColumnLabel(rankingType: MarketRankingType, column: MarketRankingColumn): string {
  if (column !== 'change_percent') return marketRankingColumnLabels[column]
  return rankingType === 'gainers' ? '涨幅' : rankingType === 'losers' ? '跌幅' : '涨跌幅'
}

export function rankingColumnsFor(rankingType: MarketRankingType): MarketRankingColumn[] {
  return columnsByRanking[rankingType]
}

export function compactIndustryName(industryName: string | null | undefined): string {
  if (!industryName?.trim()) return '--'
  const source = industryName.trim()
  const code = source.match(/^[A-Z]\d{2}/i)?.[0]?.toUpperCase()
  if (code && industryCodeAliases[code]) return industryCodeAliases[code]
  const normalized = source.replace(/^[A-Z]\d{2}/i, '')
  const alias = industryAliases[normalized]
  if (alias) return alias
  return normalized
}
