import { DownloadOutlined, PrinterOutlined } from '@ant-design/icons'
import { Button, Modal, Space, Tag, Typography } from 'antd'
import { useMemo } from 'react'

import type { ResearchRunDetail } from '../../types/api'
import { renderResearchHtmlDocument } from './htmlReport'

export function BriefReportPreviewModal({
  open,
  run,
  onClose,
  onDownloadHtml,
  onPrintPdf,
}: {
  open: boolean
  run: ResearchRunDetail
  onClose: () => void
  onDownloadHtml: () => void
  onPrintPdf: () => void
}) {
  const previewHtml = useMemo(
    () => (open ? renderResearchHtmlDocument(run, { embeddedPreview: true }) : ''),
    [open, run],
  )

  return (
    <Modal
      open={open}
      onCancel={onClose}
      centered
      width="min(1120px, 94vw)"
      className="brief-preview-modal"
      title={
        <Space wrap size={8} align="center">
          <Typography.Text strong style={{ color: '#f4f7fa' }}>
            {run.name}（{run.ts_code}）· 研报预览
          </Typography.Text>
          <Tag color="blue" style={{ marginInlineEnd: 0 }}>
            浅色纸感 · 同步导出样式
          </Tag>
        </Space>
      }
      footer={
        <Space wrap>
          <Button icon={<PrinterOutlined />} onClick={onPrintPdf}>
            打印 / 导出 PDF
          </Button>
          <Button type="primary" icon={<DownloadOutlined />} onClick={onDownloadHtml}>
            导出 HTML 研报
          </Button>
          <Button onClick={onClose}>关闭</Button>
        </Space>
      }
    >
      {open ? (
        <div className="brief-preview-modal__viewport">
          <iframe
            className="brief-preview-modal__frame"
            title={`${run.name} 研究简报预览`}
            srcDoc={previewHtml}
            sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox"
          />
        </div>
      ) : null}
    </Modal>
  )
}
