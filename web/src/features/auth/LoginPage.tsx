import { useState, type FormEvent } from 'react'
import { LockOutlined, MailOutlined } from '@ant-design/icons'
import { useMutation } from '@tanstack/react-query'
import { Alert, Button, Input, Typography } from 'antd'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { loginWithPassword } from '../../api/auth'
import { ApiRequestError } from '../../api/client'
import { useAuthStore } from '../../app/authStore'
import { prefetchRouteChunk } from '../../utils/prefetch'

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

export function LoginPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const setSession = useAuthStore((state) => state.setSession)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [errorMessage, setErrorMessage] = useState<string | null>(null)

  const fromPath = (location.state as { from?: string } | null)?.from || '/candidates'

  const loginMutation = useMutation({
    mutationFn: loginWithPassword,
    onSuccess: (session) => {
      setSession(session.access_token, session.user)
      prefetchRouteChunk('candidates')
      navigate(fromPath, { replace: true })
    },
    onError: (error) => {
      setErrorMessage(error instanceof ApiRequestError ? error.message : '登录失败，请稍后重试。')
    },
  })

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault()
    setErrorMessage(null)
    if (!email.trim() || !password) {
      setErrorMessage('请输入邮箱和密码。')
      return
    }
    loginMutation.mutate({ email: email.trim(), password })
  }

  return (
    <div className="auth-shell">
      <div className="obsidian-backdrop-wrap" aria-hidden="true">
        <div className="obsidian-sculpture-layer obsidian-sculpture-layer--dimmed" />
        <div className="obsidian-atmosphere-layer" />
      </div>

      <section className="auth-card" aria-label="登录 FinScope">
        <div className="auth-brand">
          <AuthBrandMark />
          <div>
            <h1 className="auth-title">FinScope</h1>
            <Typography.Text type="secondary" className="auth-subtitle">
              A 股多智能体研究终端 · 邀请制内测
            </Typography.Text>
          </div>
        </div>

        {errorMessage ? (
          <Alert type="error" showIcon title={errorMessage} style={{ marginBottom: 18 }} />
        ) : null}

        <form className="auth-form" onSubmit={handleSubmit}>
          <div className="settings-field">
            <label htmlFor="auth-login-email" className="settings-field-label">邮箱</label>
            <Input
              id="auth-login-email"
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
            <label htmlFor="auth-login-password" className="settings-field-label">密码</label>
            <Input.Password
              id="auth-login-password"
              size="large"
              prefix={<LockOutlined />}
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              placeholder="输入登录密码"
            />
          </div>

          <Button
            type="primary"
            htmlType="submit"
            size="large"
            block
            loading={loginMutation.isPending}
          >
            登录研究工作台
          </Button>
        </form>

        <div className="auth-footer-link">
          <Typography.Text type="secondary">持有内测邀请码？</Typography.Text>
          <Link to="/register">立即注册账号 →</Link>
        </div>
      </section>
    </div>
  )
}
