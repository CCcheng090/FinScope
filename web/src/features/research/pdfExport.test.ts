import { describe, expect, it, vi } from 'vitest'

import type { ResearchRunDetail } from '../../types/api'
import { downloadResearchPdf, type PdfExportEnvironment } from './pdfExport'

const run: ResearchRunDetail = {
  run_id: 'run-pdf-1',
  ts_code: '600519.SH',
  name: '贵州茅台',
  scorecard_id: 'scorecard-1',
  model_name: 'deepseek-v4-pro',
  prompt_version: 'research-v1',
  created_at: '2026-07-27T18:00:00',
  snapshot_state: 'legacy_missing',
  brief: {
    final_summary: '中文研究结论',
    risk_level: '中等',
    evidence_completeness: 0.8,
    action: 'review',
    generated_at: '2026-07-27T18:00:00',
    disclaimer: '仅用于研究辅助',
    event: {},
    assessments: [],
  },
  snapshot: null,
}

describe('downloadResearchPdf', () => {
  it('renders the archived brief and saves a PDF without opening a window or requesting data', () => {
    const save = vi.fn()
    const addImage = vi.fn()
    const addPage = vi.fn()
    const fillText = vi.fn()
    const context = {
      fillStyle: '',
      font: '',
      textBaseline: 'top',
      measureText: (text: string) => ({ width: Array.from(text).length * 14 }),
      fillRect: vi.fn(),
      fillText,
    } as unknown as CanvasRenderingContext2D
    const canvas = {
      width: 0,
      height: 0,
      getContext: () => context,
      toDataURL: () => 'data:image/png;base64,cGRm',
    } as unknown as HTMLCanvasElement
    const environment: PdfExportEnvironment = {
      createCanvas: () => canvas,
      createPdf: () => ({ addImage, addPage, save }),
    }
    const openSpy = vi.spyOn(window, 'open')
    const fetchSpy = vi.spyOn(globalThis, 'fetch')

    downloadResearchPdf(run, environment)

    expect(save).toHaveBeenCalledOnce()
    expect(save.mock.calls[0][0]).toBe('finscope-600519_SH-run-pdf-1.pdf')
    expect(addImage).toHaveBeenCalled()
    expect(fillText).toHaveBeenCalledWith(expect.stringContaining('中文研究结论'), expect.any(Number), expect.any(Number))
    expect(openSpy).not.toHaveBeenCalled()
    expect(fetchSpy).not.toHaveBeenCalled()
  })
})
