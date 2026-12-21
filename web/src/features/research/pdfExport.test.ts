import { describe, expect, it, vi } from 'vitest'

import type { ResearchRunDetail } from '../../types/api'
import { downloadResearchPdf, type PdfExportEnvironment, type PrintableIframe } from './pdfExport'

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
    risk_level: 'medium',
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
  it('renders publication HTML into a hidden iframe, invokes vector print, and cleans up on afterprint without popups or network calls', () => {
    const focus = vi.fn()
    const print = vi.fn()
    const remove = vi.fn()
    const setAttribute = vi.fn()
    const appendIframe = vi.fn((frame: PrintableIframe) => {
      // Edge may fire a synchronous about:blank load when an empty frame is attached.
      expect(frame.srcdoc).toContain('中文研究结论')
    })
    const scheduleCleanup = vi.fn()
    const afterPrintListeners: Array<() => void> = []

    const iframe: PrintableIframe = {
      style: {},
      srcdoc: '',
      onload: null,
      contentWindow: {
        focus,
        print,
        addEventListener: (type, listener) => {
          if (type === 'afterprint') afterPrintListeners.push(listener)
        },
      },
      setAttribute,
      remove,
    }

    const environment: PdfExportEnvironment = {
      createIframe: () => iframe,
      appendIframe,
      scheduleCleanup,
    }

    const openSpy = vi.spyOn(window, 'open')
    const fetchSpy = vi.spyOn(globalThis, 'fetch')

    downloadResearchPdf(run, environment)

    expect(appendIframe).toHaveBeenCalledOnce()
    expect(iframe.srcdoc).toContain('<title>finscope-600519_SH-run-pdf-1</title>')
    expect(iframe.srcdoc).toContain('中文研究结论')
    expect(iframe.srcdoc).toContain('@media print')
    expect(iframe.srcdoc).not.toContain('research-v1')
    expect(iframe.srcdoc).not.toContain('window.print()')

    // Simulate iframe load completing
    iframe.onload?.call(window, new Event('load'))
    // Re-firing onload should be idempotent
    iframe.onload?.call(window, new Event('load'))

    expect(focus).toHaveBeenCalledOnce()
    expect(print).toHaveBeenCalledOnce()
    expect(scheduleCleanup).toHaveBeenCalledOnce()
    expect(remove).not.toHaveBeenCalled()

    // Trigger afterprint cleanup
    expect(afterPrintListeners).toHaveLength(1)
    afterPrintListeners[0]()
    expect(remove).toHaveBeenCalledOnce()
    expect(openSpy).not.toHaveBeenCalled()
    expect(fetchSpy).not.toHaveBeenCalled()
  })

  it('reports a friendly error and removes the iframe when printing is unavailable', () => {
    const remove = vi.fn()
    const onError = vi.fn()
    const iframe: PrintableIframe = {
      style: {},
      srcdoc: '',
      onload: null,
      contentWindow: null,
      setAttribute: vi.fn(),
      remove,
    }

    downloadResearchPdf(
      run,
      {
        createIframe: () => iframe,
        appendIframe: vi.fn(),
        scheduleCleanup: vi.fn(),
      },
      onError,
    )

    iframe.onload?.call(window, new Event('load'))
    expect(remove).toHaveBeenCalledOnce()
    expect(onError).toHaveBeenCalledOnce()
    expect(onError.mock.calls[0][0].message).toContain('导出 HTML 研报')
  })
})
