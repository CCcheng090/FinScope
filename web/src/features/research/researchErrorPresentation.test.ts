import { describe, expect, it } from 'vitest'

import { presentRefreshError, presentResearchError } from './researchErrorPresentation'

describe('presentResearchError', () => {
  it('maps insufficient balance to a clear Chinese action prompt', () => {
    const res = presentResearchError('llm_insufficient_balance')
    expect(res.title).toBe('模型账号余额不足')
    expect(res.description).toContain('HTTP 402')
    expect(res.actionTo).toBe('/settings')
  })

  it('maps auth, model, rate limit, timeout, and connection failures distinctly', () => {
    expect(presentResearchError('llm_auth_failed').title).toBe('API Key 认证失败')
    expect(presentResearchError('llm_model_not_found').title).toBe('所选模型不可用')
    expect(presentResearchError('llm_rate_limited').title).toBe('触发接口频率限制')
    expect(presentResearchError('llm_timeout').title).toBe('模型响应超时')
    expect(presentResearchError('llm_connection_failed').title).toBe('无法连接模型服务')
    expect(presentResearchError('llm_provider_unavailable').title).toBe('模型服务商暂时不可用')
    expect(presentResearchError('llm_not_configured').title).toBe('未启用大模型服务')
  })

  it('falls back safely without exposing raw English error codes', () => {
    const res = presentResearchError('llm_request_failed')
    expect(res.title).toBe('研究简报未能完成')
    expect(res.description).not.toContain('llm_request_failed')
    expect(presentResearchError(undefined).title).toBe('研究简报未能完成')
  })

  it('formats single-stock refresh failures cleanly', () => {
    expect(presentRefreshError('provider_request_failed')).toContain('行情数据源暂不可用')
    expect(presentRefreshError(null)).toContain('保留原有本地缓存')
  })

  it('maps trial quota exhaustion and cloud regular user errors without API key instructions', () => {
    const quotaErr = presentResearchError('trial_quota_exhausted', { isCloudRegularUser: true })
    expect(quotaErr.title).toBe('免费试用次数已用完')
    expect(quotaErr.actionTo).toBe('/settings')

    const notReady = presentResearchError('llm_not_configured', { isCloudRegularUser: true })
    expect(notReady.title).toBe('云端大模型服务暂未开放')
    expect(notReady.description).not.toContain('API Key')

    const timeout = presentResearchError('llm_timeout', { isCloudRegularUser: true })
    expect(timeout.description).toContain('自动退还')

    const fallback = presentResearchError('llm_request_failed', { isCloudRegularUser: true })
    expect(fallback.description).not.toContain('API Key')
    expect(fallback.description).toContain('自动退还')
  })
})
