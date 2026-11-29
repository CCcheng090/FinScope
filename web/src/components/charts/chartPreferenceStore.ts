import { create } from 'zustand'
import { persist } from 'zustand/middleware'

export interface IndicatorParameters {
  ma: number[]
  ema: number[]
  boll: { period: number; multiplier: number }
  macd: { fast: number; slow: number; signal: number }
  kdj: { period: number; kSmooth: number; dSmooth: number }
}

export const defaultIndicatorParameters: IndicatorParameters = {
  ma: [5, 20, 60], ema: [8, 13, 21, 55, 144, 169, 288, 338], boll: { period: 20, multiplier: 2 }, macd: { fast: 12, slow: 26, signal: 9 }, kdj: { period: 9, kSmooth: 3, dSmooth: 3 },
}

const copyDefault = (): IndicatorParameters => structuredClone(defaultIndicatorParameters)
const inRange = (value: number, min: number, max: number) => Number.isInteger(value) && value >= min && value <= max

export function normalizeIndicatorParameters(input: Partial<IndicatorParameters> | undefined = {}): IndicatorParameters {
  const ma = Array.isArray(input.ma) && input.ma.length > 0 && input.ma.length <= 3 && input.ma.every((item) => inRange(item, 2, 250)) ? [...input.ma] : copyDefault().ma
  const ema = Array.isArray(input.ema) && input.ema.length === 8 && input.ema.every((item, index, values) => inRange(item, 2, 500) && (index === 0 || item > values[index - 1])) ? [...input.ema] : copyDefault().ema
  const boll = input.boll && inRange(input.boll.period, 2, 250) && Number.isFinite(input.boll.multiplier) && input.boll.multiplier >= 0.5 && input.boll.multiplier <= 5 ? { ...input.boll } : copyDefault().boll
  const macd = input.macd && inRange(input.macd.fast, 2, 100) && inRange(input.macd.slow, input.macd.fast + 1, 250) && inRange(input.macd.signal, 2, 100) ? { ...input.macd } : copyDefault().macd
  const kdj = input.kdj && inRange(input.kdj.period, 2, 100) && inRange(input.kdj.kSmooth, 1, 30) && inRange(input.kdj.dSmooth, 1, 30) ? { ...input.kdj } : copyDefault().kdj
  return { ma, ema, boll, macd, kdj }
}

interface ChartPreferenceState {
  preferences: Record<string, IndicatorParameters>
  forStock: (tsCode: string) => IndicatorParameters
  update: (tsCode: string, patch: Partial<IndicatorParameters>) => void
  reset: () => void
}

export const useChartPreferenceStore = create<ChartPreferenceState>()(persist((set, get) => ({
  preferences: {},
  forStock: (tsCode) => normalizeIndicatorParameters(get().preferences[tsCode]),
  update: (tsCode, patch) => set((state) => {
    const current = state.preferences[tsCode] ?? copyDefault()
    return { preferences: { ...state.preferences, [tsCode]: normalizeIndicatorParameters({ ...current, ...patch }) } }
  }),
  reset: () => set({ preferences: {} }),
}), { name: 'finscope-chart-preferences', partialize: (state) => ({ preferences: state.preferences }) }))
