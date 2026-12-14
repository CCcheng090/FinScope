# 左侧「研究工作台」导航改造与「系统设置」大模型/Tushare 配置设计

> 日期：2026-12-09  
> 范围：前端一级导航「自选股」→「研究工作台」（含工作台内全 A 股快速切股、最近研究与自选快捷入口）、后端持久化热更新运行时配置（LLM API Key / Base URL / Model / 超时 / max_tokens + Tushare Token）、显式连接探测接口与前端「系统设置」配置表单。

## 1. 背景与目标

1. **导航收口与工作台独立化**
   - 「今日候选」页已整合全 A 股筛选、搜索与自选股过滤，原左侧「自选股」栏目与之定位重叠；而高频使用的单股研究工作台目前没有一级导航入口。
   - 目标：将左侧第二栏改为「**研究工作台**」（主路由 `/workbench` 与 `/workbench/:tsCode`，保留 `/watchlist` 与 `/watchlist/:tsCode` 兼容重定向），在工作台顶部内置快速切股栏（全 A 股搜索 + 最近研究 + 我的自选快捷切换），点击导航即可直接进入上次研究的股票或默认推荐股。
2. **系统设置可视化配置 API Key、模型与 Tushare Token**
   - 目前修改大模型 API Key、模型名或 Tushare Token 必须手改 `.env` 并重启服务，调试与切换模型成本高。
   - 目标：在「系统设置」页提供可视化配置表单与「测试连接」按钮，支持常见 OpenAI 兼容服务商预设（DeepSeek / OpenAI / 通义千问 / 智谱 GLM / Moonshot Kimi / 自定义），保存后写入本地 SQLite（`data/` 目录不入库）并即时热生效，无需重启服务。

## 2. 安全与读写边界（遵循 AGENTS.md）

1. **密钥不落地前端**：API Key 与 Tushare Token 严禁写入 `VITE_*` 或 `localStorage`；提交后前端密码框立即清空。
2. **只读 GET 绝不返明文、绝不触发外部调用**：
   - `GET /api/v1/operations/runtime-config` 仅读取本地 SQLite 与内存 `Settings`，密钥字段只返回 `has_*` 布尔值与脱敏掩码（如 `sk-****3a9f`），绝不返回明文，也不访问 LLM 或外部行情接口。
3. **写操作与探测仅限显式 POST**：
   - 保存配置：`POST /api/v1/operations/runtime-config`
   - 测试大模型连接：`POST /api/v1/operations/runtime-config/test-llm`
   - 测试 Tushare 连接：`POST /api/v1/operations/runtime-config/test-tushare`
   - 探测失败时的错误信息只返回安全类别文案，绝不回显密钥原文。

## 3. 后端架构设计

1. **SQLite 持久化表 `runtime_settings`**（位于 `src/finscope/storage/sqlite.py`）：
   - `setting_key TEXT PRIMARY KEY`, `setting_value TEXT NOT NULL`, `updated_at TEXT NOT NULL`。
   - 约定的键：`llm_enabled`, `llm_base_url`, `llm_model`, `llm_api_key`, `llm_timeout_seconds`, `llm_max_tokens`, `tushare_token`。
   - 语义区分：键不存在 → 继承环境变量/`.env`；键值为空字符串 `""`（用于 `llm_api_key` / `tushare_token`）→ 用户显式清除覆盖（覆盖掉 `.env` 中的旧值）。
2. **运行时配置合并服务**（新增 `src/finscope/services/runtime_settings.py`）：
   - `mask_secret(value)`：统一脱敏（长度 ≤ 8 返回 `****`，否则保留首尾各 4 位）。
   - `merge_settings_with_overrides(base, overrides)`：生成生效的不可变 `Settings` 对象。
   - `resolve_effective_settings(base_settings, repository)`：供 `operations` 与 `actions` 路由统一获取最新生效配置（只读查询，表不存在时安全降级回 `base_settings`）。
   - `test_llm_connection(...)`：复用 OpenAI 兼容 SDK 发送最小探测请求（`max_tokens=8`），返回 `ok / latency_ms / message / error_code`。
   - `test_tushare_connection(...)`：调用轻量的 `pro.stock_basic(..., limit=1)` 验证 Token 连通性，返回 `ok / latency_ms / message / error_code`。
3. **服务热生效**：
   - `POST /api/v1/operations/runtime-config` 持久化更新后立即刷新 `app.state.settings`，并在 `actions.py` 与 `lifespan` 中自动合并最新 `runtime_settings`，确保不重启即可在「生成深度研究简报」和「强制刷新数据」中生效。

## 4. 前端交互设计

1. **主导航与路由**：
   - [PrimaryNav.tsx](file:///d:/Antigravity工程/mini项目/web/src/components/layout/PrimaryNav.tsx)：`自选股` (`/watchlist`) → `研究工作台` (`/workbench`)。
   - [App.tsx](file:///d:/Antigravity工程/mini项目/web/src/App.tsx)：`/workbench` 与 `/workbench/:tsCode` 指向 `WorkbenchPage`；`/watchlist` 重定向至 `/workbench`，`/watchlist/:tsCode` 重定向至 `/workbench/:tsCode`。
   - 首页 [HotStocksStrip.tsx](file:///d:/Antigravity工程/mini项目/web/src/features/overview/HotStocksStrip.tsx)、[StockScreenerTable.tsx](file:///d:/Antigravity工程/mini项目/web/src/features/overview/StockScreenerTable.tsx)、[PriorityCandidateCarousel.tsx](file:///d:/Antigravity工程/mini项目/web/src/features/overview/PriorityCandidateCarousel.tsx) 股票跳转链接统一指向 `/workbench/:tsCode`。
2. **研究工作台快速切股栏**（新增 `web/src/features/research/WorkbenchStockSwitcher.tsx`）：
   - 全 A 股搜索框（输入关键词后才按需调用 `GET /api/v1/stocks/screener?q=...&page_size=12`，初始挂载不发额外请求）；
   - 「我的自选」快捷下拉（点击展开时才按需查询自选池）；
   - 「最近研究」快捷标签（仅存代码与名称在 `localStorage`，零网络开销）；
   - 直接访问 `/workbench` 无 `:tsCode` 时，自动进入最近研究的股票；若无本地记录则自动打开自选池首只或人气榜首只股票。
3. **系统设置页升级**（[SettingsPage.tsx](file:///d:/Antigravity工程/mini项目/web/src/features/settings/SettingsPage.tsx)）：
   - 「大模型与 API Key 配置」卡片：启用开关、主流服务商快捷预设、`Base URL`、`Model`（支持预设下拉与自由输入）、`API Key` 密码框与清除按钮、高级参数（超时、`max_tokens`）、「测试大模型连接」按钮、「保存并立即生效」按钮；
   - 「行情数据源凭证（Tushare Token）」卡片：当前脱敏状态、Token 密码框与清除按钮、「测试 Tushare 连接」按钮、「保存数据源配置」按钮；
   - 「本地缓存状态与运行边界」卡片：展示 SQLite 健康统计、全市场预热状态及运维页 `/operations` 快捷入口。
