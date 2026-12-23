export interface ResearchErrorPresentation {
  title: string
  description: string
  actionLabel?: string
  actionTo?: string
}

export interface ResearchErrorContext {
  isCloudRegularUser?: boolean
}

const RESEARCH_ERROR_MAP: Record<string, ResearchErrorPresentation> = {
  trial_quota_exhausted: {
    title: '免费试用次数已用完',
    description: '当前账号的免费试用研究简报次数已用完，请联系管理员增加额度，或使用本地部署工作台配合自有 API Key 无限生成。',
    actionLabel: '查看额度详情',
    actionTo: '/settings',
  },
  too_many_active_jobs: {
    title: '在途简报任务已达上限',
    description: '当前已有多个深度研究简报正在后台生成，请等待完成后再提交新任务。',
  },
  llm_insufficient_balance: {
    title: '模型账号余额不足',
    description: '当前 API Key 余额不足（HTTP 402），请前往模型服务商充值，或在系统设置中更换 API Key。原有评分卡与缓存未被修改。',
    actionLabel: '前往系统设置',
    actionTo: '/settings',
  },
  llm_auth_failed: {
    title: 'API Key 认证失败',
    description: '当前 API Key 无效、已过期或无权限（HTTP 401/403），请在系统设置中核对并点击测试连接。原有评分卡与缓存未被修改。',
    actionLabel: '前往系统设置',
    actionTo: '/settings',
  },
  llm_model_not_found: {
    title: '所选模型不可用',
    description: '模型名称与 Base URL 不匹配或模型已下线（HTTP 404），请在系统设置中重新选择模型。原有评分卡与缓存未被修改。',
    actionLabel: '前往系统设置',
    actionTo: '/settings',
  },
  llm_rate_limited: {
    title: '触发接口频率限制',
    description: '模型服务商返回限流或配额上限（HTTP 429），请稍后再试。原有评分卡与缓存未被修改。',
  },
  llm_timeout: {
    title: '模型响应超时',
    description: '本次多智能体推理耗时超出上限，请稍后重试，或在系统设置中降低辩论轮次 / 将思考模式设为自动。原有评分卡与缓存未被修改。',
    actionLabel: '调整模型设置',
    actionTo: '/settings',
  },
  llm_connection_failed: {
    title: '无法连接模型服务',
    description: '网络或代理连接失败，请检查网络连通性与系统设置中的 Base URL。原有评分卡与缓存未被修改。',
    actionLabel: '检查配置',
    actionTo: '/settings',
  },
  llm_bad_request: {
    title: '模型请求参数不兼容',
    description: '模型接口拒绝了当前请求参数（HTTP 400），请检查系统设置中的模型名称与思考模式。原有评分卡与缓存未被修改。',
    actionLabel: '前往系统设置',
    actionTo: '/settings',
  },
  llm_provider_unavailable: {
    title: '模型服务商暂时不可用',
    description: '上游模型服务出现临时故障（5xx），请稍后再试。原有评分卡与缓存未被修改。',
  },
  llm_not_configured: {
    title: '未启用大模型服务',
    description: '请先在系统设置中开启大模型并填写有效的 API Key。',
    actionLabel: '前往系统设置',
    actionTo: '/settings',
  },
  llm_unavailable: {
    title: '大模型运行环境不可用',
    description: '请检查系统设置中的大模型开关与 API Key 配置。',
    actionLabel: '前往系统设置',
    actionTo: '/settings',
  },
  llm_output_invalid: {
    title: '模型输出未通过结构校验',
    description: '模型未能生成符合证据契约的结构化结论，请重试或切换更稳定的模型。原有评分卡与缓存未被修改。',
  },
  research_context_invalid: {
    title: '单股研究上下文不足',
    description: '当前标的缺少生成简报所需的基础评分卡数据，请先点击刷新单股缓存后重试。',
  },
  scorecard_recalculation_failed: {
    title: '评分卡重算未完成',
    description: '补齐最新证据后未能完成确定性评分卡重算，已中止本次简报生成以防评分与证据不一致，请稍后重试。',
  },
  watchlist_stock_not_found: {
    title: '未找到该股票记录',
    description: '本地缓存目录中未查到该标的，请返回今日候选重新进入。',
  },
}

const CLOUD_USER_RESEARCH_ERROR_OVERRIDES: Record<string, ResearchErrorPresentation> = {
  llm_not_configured: {
    title: '云端大模型服务暂未开放',
    description: '云端托管大模型服务暂未开启，请联系项目维护者启用后再试（本次未扣减试用额度）。',
    actionLabel: '查看云端状态',
    actionTo: '/settings',
  },
  llm_unavailable: {
    title: '云端大模型服务暂不可用',
    description: '云端托管大模型服务暂时不可用，请稍后重试或联系维护者（本次未扣减试用额度）。',
  },
  llm_insufficient_balance: {
    title: '云端模型服务暂不可用',
    description: '云端托管算力配额暂时受限，请联系维护者处理；本次预扣的试用额度已自动退还。',
  },
  llm_auth_failed: {
    title: '云端模型服务认证异常',
    description: '云端托管模型凭证校验未通过，请联系维护者处理；本次预扣的试用额度已自动退还。',
  },
  llm_model_not_found: {
    title: '云端模型服务暂不可用',
    description: '云端托管模型配置异常，请联系维护者处理；本次预扣的试用额度已自动退还。',
  },
  llm_timeout: {
    title: '模型响应超时',
    description: '本次多智能体推理耗时超出上限，预扣的试用额度已自动退还；可稍后重试或在系统设置中将辩论深度调整为 1 轮。',
    actionLabel: '调整辩论深度',
    actionTo: '/settings',
  },
  llm_connection_failed: {
    title: '云端模型连接异常',
    description: '云端模型服务暂时无法连接，本次预扣的试用额度已自动退还，请稍后重试。',
  },
  llm_bad_request: {
    title: '云端模型请求异常',
    description: '云端模型接口拒绝了本次请求，本次预扣的试用额度已自动退还，请稍后重试或联系维护者。',
  },
  llm_rate_limited: {
    title: '云端推理请求繁忙',
    description: '当前云端模型触发上游限流，本次预扣的试用额度已自动退还，请稍后重试。',
  },
  llm_provider_unavailable: {
    title: '云端模型服务暂时不可用',
    description: '上游模型服务出现临时故障，本次预扣的试用额度已自动退还，请稍后重试。',
  },
  llm_output_invalid: {
    title: '模型输出未通过结构校验',
    description: '本次推理未能通过证据契约校验，预扣的试用额度已自动退还，请稍后重试。',
  },
  scorecard_recalculation_failed: {
    title: '评分卡重算未完成',
    description: '补齐最新证据后未能完成评分卡重算，已中止本次简报生成，预扣的试用额度已自动退还，请稍后重试。',
  },
}

const DEFAULT_RESEARCH_ERROR: ResearchErrorPresentation = {
  title: '研究简报未能完成',
  description: '模型接口请求失败，请在系统设置中点击「测试连接」排查 API Key、余额与网络状态。原有评分卡与缓存未被修改。',
  actionLabel: '前往系统设置',
  actionTo: '/settings',
}

const DEFAULT_CLOUD_USER_RESEARCH_ERROR: ResearchErrorPresentation = {
  title: '研究简报未能完成',
  description: '云端研究简报生成未完成，本次预扣的试用额度已自动退还；原有评分卡与缓存未被修改，请稍后重试。',
}

export function presentResearchError(
  errorCode: string | null | undefined,
  context?: ResearchErrorContext,
): ResearchErrorPresentation {
  if (context?.isCloudRegularUser) {
    if (errorCode && errorCode in CLOUD_USER_RESEARCH_ERROR_OVERRIDES) {
      return CLOUD_USER_RESEARCH_ERROR_OVERRIDES[errorCode]
    }
    if (errorCode && errorCode in RESEARCH_ERROR_MAP) {
      return RESEARCH_ERROR_MAP[errorCode]
    }
    return DEFAULT_CLOUD_USER_RESEARCH_ERROR
  }
  if (errorCode && errorCode in RESEARCH_ERROR_MAP) {
    return RESEARCH_ERROR_MAP[errorCode]
  }
  return DEFAULT_RESEARCH_ERROR
}

const REFRESH_ERROR_MAP: Record<string, string> = {
  provider_request_failed: '行情数据源暂不可用，请稍后重试；已保留原有缓存。',
  scorecard_recalculation_failed: '日线已更新但评分卡重算失败，已保留原有评分。',
  data_incomplete: '部分数据域暂未覆盖，其余已更新至最新本地缓存。',
  watchlist_stock_not_found: '本地目录中未找到该标的。',
}

export function presentRefreshError(errorCode: string | null | undefined): string {
  if (errorCode && errorCode in REFRESH_ERROR_MAP) {
    return REFRESH_ERROR_MAP[errorCode]
  }
  return '单股缓存刷新未完成，已保留原有本地缓存。'
}
