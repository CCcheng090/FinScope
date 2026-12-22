import { DownloadOutlined } from '@ant-design/icons'
import { Button, Checkbox, Modal, Space, Tag, Typography } from 'antd'
import { useMemo } from 'react'

import type { ResearchRunDetail } from '../../types/api'
import { renderResearchHtmlDocument, type HtmlReportOptions } from './htmlReport'

export function BriefReportPreviewModal({
  open,
  run,
  options,
  onOptionsChange,
  onClose,
  onDownloadHtml,
}: {
  open: boolean
  run: ResearchRunDetail
  options: Required<Pick<HtmlReportOptions, 'includeDebate' | 'includeSources'>>
  onOptionsChange: (next: Required<Pick<HtmlReportOptions, 'includeDebate' | 'includeSources'>>) => void
  onClose: () => void
  onDownloadHtml: () => void
}) {
  const previewHtml = useMemo(
    () =>
      open
        ? renderResearchHtmlDocument(run, {
            includeDebate: options.includeDebate,
            includeSources: options.includeSources,
            embeddedPreview: true,
          })
        : '',
    [open, options.includeDebate, options.includeSources, run],
  )

  const editionLabel = options.includeDebate && options.includeSources
    ? '完整版（含辩论与溯源）'
    : options.includeDebate
      ? '研报 + 辩论过程'
      : options.includeSources
        ? '研报 + 证据溯源'
        : '精简阅读版'

  return (
    <Modal
      open={open}
      onCancel={onClose}
      centered
      width="min(1140px, 95vw)"
      className="brief-preview-modal"
      title={
        <Space wrap size={8} align="center">
          <Typography.Text strong style={{ color: '#f4f7fa' }}>
            {run.name}（{run.ts_code}）· HTML 研报预览
          </Typography.Text>
          <Tag color="blue" style={{ marginInlineEnd: 0 }}>
            {editionLabel}
          </Tag>
        </Space>
      }
      footer={
        <div className="brief-preview-modal__footer">
          <Space wrap size={16}>
            <Checkbox
              checked={options.includeDebate}
              onChange={(event) => onOptionsChange({ ...options, includeDebate: event.target.checked })}
            >
              附带多空辩论与分析师过程
            </Checkbox>
            <Checkbox
              checked={options.includeSources}
              onChange={(event) => onOptionsChange({ ...options, includeSources: event.target.checked })}
            >
              附带可溯源证据附录
            </Checkbox>
          </Space>
          <Space wrap>
            <Button type="primary" icon={<DownloadOutlined />} onClick={onDownloadHtml}>
              导出 HTML 研报
            </Button>
            <Button onClick={onClose}>关闭</Button>
          </Space>
        </div>
      }
    >
      {open ? (
        <div className="brief-preview-modal__viewport">
          <iframe
            className="brief-preview-modal__frame"
            title={`${run.name} 研究简报预览`}
            srcDoc={previewHtml}
            sandbox="allow-scripts allow-popups allow-popups-to-escape-sandbox"
          />
        </div>
      ) : null}
    </Modal>
  )
}
