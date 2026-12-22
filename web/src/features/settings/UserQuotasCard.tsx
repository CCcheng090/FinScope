import { useState } from 'react'
import { EditOutlined, UserOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Button,
  Card,
  Input,
  InputNumber,
  Modal,
  Segmented,
  Space,
  Table,
  Tag,
  Typography,
  message,
} from 'antd'
import { adjustUserQuota, listUsers, type UserAdminSummary } from '../../api/auth'
import { ApiRequestError } from '../../api/client'

type AdjustMode = 'delta' | 'set_total'

function formatDateTime(value: string | null): string {
  if (!value) return '从未'
  return new Date(value).toLocaleString('zh-CN', { hour12: false })
}

export function UserQuotasCard() {
  const queryClient = useQueryClient()
  const [messageApi, contextHolder] = message.useMessage()
  const [editingUser, setEditingUser] = useState<UserAdminSummary | null>(null)
  const [adjustMode, setAdjustMode] = useState<AdjustMode>('delta')
  const [deltaValue, setDeltaValue] = useState<number>(5)
  const [totalValue, setTotalValue] = useState<number>(10)
  const [note, setNote] = useState('')

  const usersQuery = useQuery({
    queryKey: ['auth-users'],
    queryFn: ({ signal }) => listUsers(signal),
    staleTime: 15_000,
  })

  const adjustMutation = useMutation({
    mutationFn: ({ userId, payload }: { userId: string; payload: { delta?: number; set_total?: number; note?: string } }) =>
      adjustUserQuota(userId, payload),
    onSuccess: async (updated) => {
      setEditingUser(null)
      setNote('')
      const remaining = updated.brief_quota.remaining
      messageApi.success(
        updated.brief_quota.unlimited
          ? `已更新 ${updated.display_name} 的额度记录`
          : `已更新 ${updated.display_name} 的简报额度（当前剩余 ${remaining ?? 0} / ${updated.brief_quota.total} 次）`,
      )
      await queryClient.invalidateQueries({ queryKey: ['auth-users'] })
    },
    onError: (error) => {
      messageApi.error(
        error instanceof ApiRequestError
          ? error.message
          : '调整额度失败，请检查输入数值后重试',
      )
    },
  })

  const openAdjustModal = (target: UserAdminSummary) => {
    setEditingUser(target)
    setAdjustMode('delta')
    setDeltaValue(5)
    setTotalValue(Math.max(target.brief_quota.total, target.brief_quota.used + target.brief_quota.reserved))
    setNote('')
  }

  const handleConfirm = () => {
    if (!editingUser) return
    if (adjustMode === 'delta') {
      if (!Number.isInteger(deltaValue) || deltaValue === 0) {
        messageApi.warning('请输入非零的增减次数')
        return
      }
      adjustMutation.mutate({
        userId: editingUser.user_id,
        payload: { delta: deltaValue, note: note.trim() },
      })
      return
    }
    const minimum = editingUser.brief_quota.used + editingUser.brief_quota.reserved
    if (!Number.isInteger(totalValue) || totalValue < minimum) {
      messageApi.warning(`总额度不能低于已用与进行中之和（${minimum} 次）`)
      return
    }
    adjustMutation.mutate({
      userId: editingUser.user_id,
      payload: { set_total: totalValue, note: note.trim() },
    })
  }

  return (
    <Card
      className="content-panel settings-config-card"
      title={<Space><UserOutlined /><span>用户与简报试用额度管理（管理员）</span></Space>}
      extra={<Tag color="blue">支持后续充值/会员扩充</Tag>}
    >
      {contextHolder}
      <Table<UserAdminSummary>
        rowKey="user_id"
        size="small"
        loading={usersQuery.isLoading}
        pagination={{ pageSize: 10, hideOnSinglePage: true }}
        locale={{ emptyText: '暂无注册用户' }}
        dataSource={usersQuery.data?.items ?? []}
        columns={[
          {
            title: '用户',
            render: (_, row) => (
              <Space orientation="vertical" size={0}>
                <Space size={6}>
                  <Typography.Text strong>{row.display_name}</Typography.Text>
                  <Tag color={row.role === 'admin' ? 'green' : 'blue'}>
                    {row.role === 'admin' ? '管理员' : '普通用户'}
                  </Tag>
                  {!row.is_active ? <Tag color="default">已停用</Tag> : null}
                </Space>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>{row.email}</Typography.Text>
              </Space>
            ),
          },
          {
            title: '邀请码',
            dataIndex: 'invited_by_code',
            className: 'numeric',
            render: (val: string | null) => val ? <Typography.Text code>{val}</Typography.Text> : '—',
          },
          {
            title: '简报额度（剩余 / 总额）',
            className: 'numeric',
            render: (_, row) => {
              if (row.brief_quota.unlimited) {
                return <Tag color="green">不限次数</Tag>
              }
              const rem = row.brief_quota.remaining ?? 0
              return (
                <Space size={6}>
                  <Tag color={rem > 0 ? 'cyan' : 'warning'} className="numeric">
                    剩余 {rem} / {row.brief_quota.total}
                  </Tag>
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    已用 {row.brief_quota.used}
                    {row.brief_quota.reserved > 0 ? ` · 进行中 ${row.brief_quota.reserved}` : ''}
                  </Typography.Text>
                </Space>
              )
            },
          },
          {
            title: '最近登录',
            dataIndex: 'last_login_at',
            className: 'numeric',
            render: (val: string | null) => formatDateTime(val),
          },
          {
            title: '操作',
            align: 'right',
            render: (_, row) => (
              row.role === 'admin' ? (
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>管理员不限</Typography.Text>
              ) : (
                <Button
                  size="small"
                  icon={<EditOutlined aria-hidden="true" />}
                  onClick={() => openAdjustModal(row)}
                >
                  调整额度
                </Button>
              )
            ),
          },
        ]}
      />

      <Modal
        open={editingUser !== null}
        title={editingUser ? `调整简报额度 · ${editingUser.display_name}` : '调整简报额度'}
        okText="确认调整"
        cancelText="取消"
        confirmLoading={adjustMutation.isPending}
        onCancel={() => setEditingUser(null)}
        onOk={handleConfirm}
      >
        {editingUser ? (
          <div className="settings-form-stack" style={{ marginTop: 12 }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              当前状态：总额 {editingUser.brief_quota.total} 次，已用 {editingUser.brief_quota.used} 次，进行中预扣 {editingUser.brief_quota.reserved} 次，剩余 {editingUser.brief_quota.remaining ?? 0} 次。
            </Typography.Text>

            <div className="settings-field">
              <span className="settings-field-label">调整方式</span>
              <Segmented
                block
                value={adjustMode}
                onChange={(val) => setAdjustMode(val as AdjustMode)}
                options={[
                  { label: '按增量增减（+/-）', value: 'delta' },
                  { label: '直接设定总额度', value: 'set_total' },
                ]}
              />
            </div>

            {adjustMode === 'delta' ? (
              <div className="settings-field">
                <label htmlFor="quota-adjust-delta" className="settings-field-label">增减次数（正数增加，负数扣减）</label>
                <InputNumber
                  id="quota-adjust-delta"
                  min={-1000}
                  max={1000}
                  precision={0}
                  value={deltaValue}
                  onChange={(val) => { if (typeof val === 'number') setDeltaValue(val) }}
                  style={{ width: '100%' }}
                />
              </div>
            ) : (
              <div className="settings-field">
                <label htmlFor="quota-adjust-total" className="settings-field-label">
                  目标总额度（不低于 {editingUser.brief_quota.used + editingUser.brief_quota.reserved}）
                </label>
                <InputNumber
                  id="quota-adjust-total"
                  min={editingUser.brief_quota.used + editingUser.brief_quota.reserved}
                  max={10000}
                  precision={0}
                  value={totalValue}
                  onChange={(val) => { if (typeof val === 'number') setTotalValue(val) }}
                  style={{ width: '100%' }}
                />
              </div>
            )}

            <div className="settings-field">
              <label htmlFor="quota-adjust-note" className="settings-field-label">调整备注（写入账本，可选）</label>
              <Input
                id="quota-adjust-note"
                value={note}
                onChange={(event) => setNote(event.target.value)}
                placeholder="例如：内测反馈赠送 10 次"
                maxLength={120}
              />
            </div>
          </div>
        ) : null}
      </Modal>
    </Card>
  )
}
