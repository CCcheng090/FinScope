import type { ResearchRunDetail } from '../../types/api'
import { safeReportBasename } from './briefReportModel'
import { renderResearchHtmlDocument } from './htmlReport'

export interface PrintableWindow {
  focus: () => void
  print: () => void
  addEventListener?: (type: string, listener: () => void, options?: { once?: boolean }) => void
}

export interface PrintableIframe {
  style: Partial<CSSStyleDeclaration>
  srcdoc: string
  onload: HTMLIFrameElement['onload']
  contentWindow: PrintableWindow | null
  setAttribute: (name: string, value: string) => void
  remove: () => void
}

export interface PdfExportEnvironment {
  createIframe: () => PrintableIframe
  appendIframe: (iframe: PrintableIframe) => void
  scheduleCleanup: (callback: () => void, delayMs: number) => void
}

const CLEANUP_FALLBACK_MS = 60_000

const defaultEnvironment: PdfExportEnvironment = {
  createIframe: () => document.createElement('iframe'),
  appendIframe: (iframe) => {
    document.body.appendChild(iframe as unknown as Node)
  },
  scheduleCleanup: (callback, delayMs) => {
    window.setTimeout(callback, delayMs)
  },
}

/**
 * Renders the archived brief with the publication-grade light HTML template and A4 @media print
 * rules inside a hidden iframe, then invokes the browser's native vector print / Save-as-PDF
 * pipeline. Produces searchable Chinese vector PDFs with zero extra dependencies or API calls.
 */
export function downloadResearchPdf(
  run: ResearchRunDetail,
  environment: PdfExportEnvironment = defaultEnvironment,
  onError?: (error: Error) => void,
): void {
  const html = renderResearchHtmlDocument(run, {
    embeddedPreview: true,
    documentTitle: safeReportBasename(run),
  })

  const iframe = environment.createIframe()
  iframe.setAttribute('aria-hidden', 'true')
  iframe.setAttribute('tabindex', '-1')
  iframe.style.position = 'fixed'
  iframe.style.right = '0'
  iframe.style.bottom = '0'
  iframe.style.width = '0'
  iframe.style.height = '0'
  iframe.style.border = '0'
  iframe.style.visibility = 'hidden'
  iframe.style.pointerEvents = 'none'

  let cleaned = false
  let printed = false
  const cleanup = () => {
    if (cleaned) return
    cleaned = true
    iframe.onload = null
    iframe.remove()
  }

  const reportFailure = (message: string) => {
    cleanup()
    const error = new Error(message)
    if (onError) onError(error)
    else throw error
  }

  iframe.onload = () => {
    if (printed) return
    printed = true
    const frameWindow = iframe.contentWindow
    if (!frameWindow || typeof frameWindow.print !== 'function') {
      reportFailure('当前浏览器环境不支持 PDF 打印导出，请先使用「导出 HTML 研报」后在浏览器中打印另存为 PDF。')
      return
    }
    frameWindow.addEventListener?.('afterprint', cleanup, { once: true })
    environment.scheduleCleanup(cleanup, CLEANUP_FALLBACK_MS)
    try {
      frameWindow.focus()
      frameWindow.print()
    } catch {
      reportFailure('无法唤起浏览器 PDF 打印窗口，请先使用「导出 HTML 研报」后在浏览器中打印另存为 PDF。')
    }
  }

  iframe.srcdoc = html
  environment.appendIframe(iframe)
}
