import { useState } from 'react'
import { CopyOutlined, PlusOutlined, StopOutlined, TeamOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Button,
  Card,
  Input,
  InputNumber,
  Modal,
  Popconfirm,
  Space,
  Table,
  Tag,
  Typography,
  message,
} from 'antd'
import { useAuthStore } from '../../app/authStore'
import {
  createInviteCode,
  listInviteCodes,
  revokeInviteCode,
  type InviteCode,
} from '../../api/auth'

function formatExpiry(value: string | null): string {
  if (!value) return '永久有效'
  return new Date(value).toLocaleDateString('zh-CN')
}

export function InviteCodesCard() {
  const queryClient = useQueryClient()
  const defaultTrialBriefQuota = useAuthStore((state) => state.defaultTrialBriefQuota)
  const [messageApi, contextHolder] = message.useMessage()
  const [modalOpen, setModalOpen] = useState(false)
  const [maxUses, setMaxUses] = useState<number>(5)
  const [expiresDays, setExpiresDays] = useState<number>(30)
  const [initialBriefQuota, setInitialBriefQuota] = useState<number | null>(null)
  const [note, setNote] = useState('')

  const invitesQuery = useQuery({
    queryKey: ['auth-invites'],
    queryFn: ({ signal }) => listInviteCodes(signal),
    staleTime: 15_000,
  })

  const createMutation = useMutation({
    mutationFn: createInviteCode,
    onSuccess: async (created) => {
      setModalOpen(false)
      setNote('')
      setInitialBriefQuota(null)
      messageApi.success(`邀请码 ${created.code} 已生成`)
      await queryClient.invalidateQueries({ queryKey: ['auth-invites'] })
    },
    onError: () => {
      messageApi.error('生成邀请码失败，请稍后重试')
    },
  })

  const revokeMutation = useMutation({
    mutationFn: revokeInviteCode,
    onSuccess: async (res) => {
      messageApi.success(`邀请码 ${res.code} 已作废`)
      await queryClient.invalidateQueries({ queryKey: ['auth-invites'] })
    },
    onError: () => {
      messageApi.error('作废邀请码失败，请稍后重试')
    },
  })

  const handleCopy = async (code: string) => {
    try {
      await navigator.clipboard.writeText(code)
      messageApi.success(`已复制邀请码 ${code}`)
    } catch {
      messageApi.info(`邀请码：${code}`)
    }
  }

  return (
    <Card
      className="content-panel settings-config-card"
      title={<Space><TeamOutlined /><span>内测邀请码管理（管理员）</span></Space>}
      extra={
        <Button
          type="primary"
          size="small"
          icon={<PlusOutlined aria-hidden="true" />}
          onClick={() => setModalOpen(true)}
        >
          生成邀请码
        </Button>
      }
    >
      {contextHolder}
      <Table<InviteCode>
        rowKey="code"
        size="small"
        loading={invitesQuery.isLoading}
        pagination={false}
        locale={{ emptyText: '暂未创建邀请码' }}
        dataSource={invitesQuery.data?.items ?? []}
        columns={[
          {
            title: '邀请码',
            dataIndex: 'code',
            render: (code: string) => (
              <Space size={6}>
                <Typography.Text code className="numeric">{code}</Typography.Text>
                <Button
                  type="text"
                  size="small"
                  icon={<CopyOutlined aria-hidden="true" />}
                  aria-label={`复制邀请码 ${code}`}
                  onClick={() => { void handleCopy(code) }}
                />
              </Space>
            ),
          },
          {
            title: '用量',
            className: 'numeric',
            render: (_, row) => `${row.used_count} / ${row.max_uses}`,
          },
          {
            title: '初始简报额度',
            dataIndex: 'initial_brief_quota',
            className: 'numeric',
            render: (val: number | null | undefined) => (
              val === null || val === undefined
                ? `默认（${defaultTrialBriefQuota} 次）`
                : `${val} 次`
            ),
          },
          {
            title: '有效期至',
            dataIndex: 'expires_at',
            className: 'numeric',
            render: (val: string | null) => formatExpiry(val),
          },
          {
            title: '备注',
            dataIndex: 'note',
            render: (val: string) => val || '—',
          },
          {
            title: '状态',
            render: (_, row) => (
              row.revoked_at
                ? <Tag color="default">已作废</Tag>
                : row.active
                  ? <Tag color="green">可用</Tag>
                  : <Tag color="warning">已用完/过期</Tag>
            ),
          },
          {
            title: '操作',
            align: 'right',
            render: (_, row) => (
              row.revoked_at ? null : (
                <Popconfirm
                  title={`确认作废邀请码 ${row.code}？`}
                  description="作废后该邀请码不可再用于新用户注册，已注册用户不受影响。"
                  okText="作废"
                  cancelText="取消"
                  onConfirm={() => revokeMutation.mutate(row.code)}
                >
                  <Button
                    type="text"
                    danger
                    size="small"
                    icon={<StopOutlined aria-hidden="true" />}
                    loading={revokeMutation.isPending}
                  >
                    作废
                  </Button>
                </Popconfirm>
              )
            ),
          },
        ]}
      />

      <Modal
        open={modalOpen}
        title="生成内测邀请码"
        okText="生成"
        cancelText="取消"
        confirmLoading={createMutation.isPending}
        onCancel={() => setModalOpen(false)}
        onOk={() => {
          createMutation.mutate({
            max_uses: maxUses,
            expires_days: expiresDays > 0 ? expiresDays : null,
            note: note.trim(),
            initial_brief_quota: initialBriefQuota,
          })
        }}
      >
        <div className="settings-form-stack" style={{ marginTop: 12 }}>
          <div className="settings-field">
            <label htmlFor="invite-max-uses" className="settings-field-label">最大可用人数</label>
            <InputNumber
              id="invite-max-uses"
              min={1}
              max={500}
              value={maxUses}
              onChange={(val) => { if (typeof val === 'number') setMaxUses(val) }}
              style={{ width: '100%' }}
            />
          </div>
          <div className="settings-field">
            <label htmlFor="invite-expires-days" className="settings-field-label">有效天数</label>
            <InputNumber
              id="invite-expires-days"
              min={1}
              max={365}
              value={expiresDays}
              onChange={(val) => { if (typeof val === 'number') setExpiresDays(val) }}
              style={{ width: '100%' }}
            />
          </div>
          <div className="settings-field">
            <label htmlFor="invite-brief-quota" className="settings-field-label">
              赠送免费简报次数（留空采用系统默认 {defaultTrialBriefQuota} 次）
            </label>
            <InputNumber
              id="invite-brief-quota"
              min={0}
              max={1000}
              precision={0}
              value={initialBriefQuota}
              onChange={(val) => setInitialBriefQuota(typeof val === 'number' ? val : null)}
              placeholder={`留空默认 ${defaultTrialBriefQuota} 次`}
              style={{ width: '100%' }}
            />
          </div>
          <div className="settings-field">
            <label htmlFor="invite-note" className="settings-field-label">备注（可选）</label>
            <Input
              id="invite-note"
              value={note}
              onChange={(event) => setNote(event.target.value)}
              placeholder="例如：第一批内测群"
              maxLength={120}
            />
          </div>
        </div>
      </Modal>
    </Card>
  )
}
