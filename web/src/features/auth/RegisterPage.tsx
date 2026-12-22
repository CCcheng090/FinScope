import { useState, type FormEvent } from 'react'
import { KeyOutlined, LockOutlined, MailOutlined, UserOutlined } from '@ant-design/icons'
import { useMutation } from '@tanstack/react-query'
import { Alert, Button, Input, Typography } from 'antd'
import { Link, useNavigate } from 'react-router-dom'
import { registerWithInvite } from '../../api/auth'
import { ApiRequestError } from '../../api/client'
import { useAuthStore } from '../../app/authStore'

function AuthBrandMark() {
  return (
    <svg width="40" height="40" viewBox="0 0 36 36" fill="none" aria-hidden="true">
      <circle cx="18" cy="18" r="15.5" stroke="rgba(255,255,255,0.22)" strokeWidth="1.3" />
      <circle cx="18" cy="18" r="10.5" stroke="#8CF8B0" strokeWidth="1.75" strokeDasharray="46 18" strokeLinecap="round" />
      <circle cx="18" cy="18" r="5" stroke="rgba(255,255,255,0.9)" strokeWidth="1.6" />
      <circle cx="24" cy="9" r="2" fill="#8CF8B0" />
    </svg>
  )
}

export function RegisterPage() {
  const navigate = useNavigate()
  const setSession = useAuthStore((state) => state.setSession)
  const [inviteCode, setInviteCode] = useState('')
  const [email, setEmail] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const registerMutation = useMutation({
    mutationFn: registerWithInvite,
    onSuccess: (session) => {
      setSession(session.access_token, session.user)
      navigate('/candidates', { replace: true })
    },
    onError: (error) => {
      setErrorMessage(error instanceof ApiRequestError ? error.message : '注册失败，请核对信息后重试。')
    },
  })

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault()
    setErrorMessage(null)
    if (!inviteCode.trim()) {
      setErrorMessage('请填写内测邀请码。')
      return
    }
    if (!email.trim()) {
      setErrorMessage('请输入有效的邮箱地址。')
      return
    }
    if (password.length < 8) {
      setErrorMessage('密码长度需至少 8 位。')
      return
    }
    if (password !== confirmPassword) {
      setErrorMessage('两次输入的密码不一致。')
      return
    }
    registerMutation.mutate({
      invite_code: inviteCode.trim().toUpperCase(),
      email: email.trim(),
      display_name: displayName.trim(),
      password,
    })
  }

  return (
    <div className="auth-shell">
      <div className="obsidian-backdrop-wrap" aria-hidden="true">
        <div className="obsidian-sculpture-layer obsidian-sculpture-layer--dimmed" />
        <div className="obsidian-atmosphere-layer" />
      </div>

      <section className="auth-card" aria-label="邀请码注册">
        <div className="auth-brand">
          <AuthBrandMark />
          <div>
            <h1 className="auth-title">创建内测账号</h1>
            <Typography.Text type="secondary" className="auth-subtitle">
              云端托管行情与大模型 · 注册即享免费试用研究简报
            </Typography.Text>
          </div>
        </div>

        {errorMessage ? (
          <Alert type="error" showIcon title={errorMessage} style={{ marginBottom: 18 }} />
        ) : null}

        <form className="auth-form" onSubmit={handleSubmit}>
          <div className="settings-field">
            <label htmlFor="auth-register-invite" className="settings-field-label">内测邀请码</label>
            <Input
              id="auth-register-invite"
              size="large"
              prefix={<KeyOutlined />}
              value={inviteCode}
              onChange={(event) => setInviteCode(event.target.value)}
              placeholder="FS-XXXX-XXXX"
            />
          </div>

          <div className="settings-field">
            <label htmlFor="auth-register-email" className="settings-field-label">邮箱</label>
            <Input
              id="auth-register-email"
              type="email"
              size="large"
              prefix={<MailOutlined />}
              autoComplete="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="name@example.com"
            />
          </div>

          <div className="settings-field">
            <label htmlFor="auth-register-name" className="settings-field-label">昵称（可选）</label>
            <Input
              id="auth-register-name"
              size="large"
              prefix={<UserOutlined />}
              value={displayName}
              onChange={(event) => setDisplayName(event.target.value)}
              placeholder="研究工作台显示名称"
            />
          </div>

          <div className="settings-field">
            <label htmlFor="auth-register-password" className="settings-field-label">密码（至少 8 位）</label>
            <Input.Password
              id="auth-register-password"
              size="large"
              prefix={<LockOutlined />}
              autoComplete="new-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="设置登录密码"
            />
          </div>

          <div className="settings-field">
            <label htmlFor="auth-register-confirm" className="settings-field-label">确认密码</label>
            <Input.Password
              id="auth-register-confirm"
              size="large"
              prefix={<LockOutlined />}
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(event) => setConfirmPassword(event.target.value)}
              placeholder="再次输入密码"
            />
          </div>

          <Button
            type="primary"
            htmlType="submit"
            size="large"
            block
            loading={registerMutation.isPending}
          >
            完成注册并进入工作台
          </Button>
        </form>

        <div className="auth-footer-link">
          <Typography.Text type="secondary">已有账号？</Typography.Text>
          <Link to="/login">返回登录 →</Link>
        </div>
      </section>
    </div>
  )
}
