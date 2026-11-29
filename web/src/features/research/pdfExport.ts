import { jsPDF } from 'jspdf'

import type { ResearchRunDetail } from '../../types/api'
import { frozenRunMarkdown, safeFrozenFilename } from './frozenMarkdown'

const PAGE_WIDTH = 595.28
const PAGE_HEIGHT = 841.89
const SCALE = 2
const MARGIN = 42 * SCALE
const CONTENT_WIDTH = PAGE_WIDTH * SCALE - MARGIN * 2
const CONTENT_BOTTOM = PAGE_HEIGHT * SCALE - MARGIN

type PdfDocument = {
  addImage: (imageData: string, format: 'PNG', x: number, y: number, width: number, height: number, alias?: string, compression?: 'FAST') => unknown
  addPage: () => unknown
  save: (filename: string) => unknown
}

export type PdfExportEnvironment = {
  createCanvas: () => HTMLCanvasElement
  createPdf: () => PdfDocument
}

type PdfLine = {
  text: string
  font: string
  color: string
  lineHeight: number
}

const defaultEnvironment: PdfExportEnvironment = {
  createCanvas: () => document.createElement('canvas'),
  createPdf: () => new jsPDF({ unit: 'pt', format: 'a4', compress: true }),
}

function removeMarkdownEscapes(value: string) {
  return value.replace(/\\([\\`*_{}[\]<>()#+.!|~-])/g, '$1')
}

function styleForMarkdownLine(line: string): Omit<PdfLine, 'text'> {
  if (line.startsWith('# ')) return { font: '700 34px "Microsoft YaHei", "Noto Sans SC", sans-serif', color: '#142b4d', lineHeight: 52 }
  if (line.startsWith('## ')) return { font: '700 25px "Microsoft YaHei", "Noto Sans SC", sans-serif', color: '#1e4f91', lineHeight: 42 }
  if (line.startsWith('### ')) return { font: '700 20px "Microsoft YaHei", "Noto Sans SC", sans-serif', color: '#2b5e9e', lineHeight: 34 }
  return { font: '400 17px "Microsoft YaHei", "Noto Sans SC", sans-serif', color: '#1c2e46', lineHeight: 29 }
}

function normaliseMarkdownLine(line: string) {
  const content = line.replace(/^#{1,3}\s+/, '').replace(/^-\s+/, '• ')
  return removeMarkdownEscapes(content)
}

function wrapLine(context: CanvasRenderingContext2D, text: string, maxWidth: number) {
  if (!text) return ['']
  const pieces: string[] = []
  let current = ''
  for (const character of Array.from(text)) {
    const next = current + character
    if (current && context.measureText(next).width > maxWidth) {
      pieces.push(current)
      current = character
    } else current = next
  }
  if (current) pieces.push(current)
  return pieces
}

function markdownLines(context: CanvasRenderingContext2D, markdown: string): PdfLine[] {
  return markdown.split('\n').flatMap((rawLine) => {
    const style = styleForMarkdownLine(rawLine)
    const text = normaliseMarkdownLine(rawLine)
    context.font = style.font
    return wrapLine(context, text, CONTENT_WIDTH).map((wrapped) => ({ ...style, text: wrapped }))
  })
}

function drawPageFrame(context: CanvasRenderingContext2D, page: number) {
  context.fillStyle = '#ffffff'
  context.fillRect(0, 0, PAGE_WIDTH * SCALE, PAGE_HEIGHT * SCALE)
  context.fillStyle = '#6c7e95'
  context.font = '400 14px "Microsoft YaHei", "Noto Sans SC", sans-serif'
  context.textBaseline = 'top'
  context.fillText('FinScope · 结构化研究简报（归档快照）', MARGIN, 30)
  context.fillText(`第 ${page} 页`, PAGE_WIDTH * SCALE - MARGIN - 58, 30)
}

/**
 * Generates a local PDF from the immutable archived brief. Canvas keeps Chinese text
 * browser-rendered before jsPDF embeds each page, so no API call or popup is required.
 */
export function downloadResearchPdf(run: ResearchRunDetail, environment: PdfExportEnvironment = defaultEnvironment) {
  const canvas = environment.createCanvas()
  canvas.width = PAGE_WIDTH * SCALE
  canvas.height = PAGE_HEIGHT * SCALE
  const context = canvas.getContext('2d')
  if (!context) throw new Error('当前浏览器不支持 PDF 导出所需的画布能力。')

  const pdf = environment.createPdf()
  const lines = markdownLines(context, frozenRunMarkdown(run))
  let cursor = 0
  let page = 1
  while (cursor < lines.length) {
    drawPageFrame(context, page)
    let y = 74 * SCALE
    while (cursor < lines.length && y + lines[cursor].lineHeight <= CONTENT_BOTTOM) {
      const line = lines[cursor]
      context.font = line.font
      context.fillStyle = line.color
      context.fillText(line.text, MARGIN, y)
      y += line.lineHeight
      cursor += 1
    }
    pdf.addImage(canvas.toDataURL('image/png'), 'PNG', 0, 0, PAGE_WIDTH, PAGE_HEIGHT, undefined, 'FAST')
    if (cursor < lines.length) {
      pdf.addPage()
      page += 1
    }
  }
  pdf.save(safeFrozenFilename(run).replace(/\.md$/, '.pdf'))
}
