# Spec: 双模式边界划分与云端试用额度体系（Cloud Hosted vs Local Workbench）

## 1. 目标与非目标

### 目标
明确划分 FinScope 两种运行模式的权限、凭证与策略边界，为后续云端商业化收费打好架构基础：

1. **模式 A：云端邀请注册模式（`FINSCOPE_AUTH_REQUIRED=true`，如 `https://finscope.studio`）**
   - **普通邀请注册用户（`role="user"`）**：
     - **零密钥门槛，统一使用云端托管配置**：无需也不可自填 `LLM API Key` 与 `Tushare Token`，由后端统一使用维护者在云端配置的平台大模型凭证与 2000 积分 Tushare 行情数据源；普通用户不可修改模型/Base URL/思考模式/开关或调用连接测试，但**允许选择 `1` 轮或 `2` 轮多空辩论深度**（禁止选 `3` 轮以控制云端成本）。
     - **有限次数免费试用研究简报**：默认每人赠送 **5 次**免费试用额度（支持环境变量 `FINSCOPE_DEFAULT_TRIAL_BRIEF_QUOTA` 与单条邀请码 `initial_brief_quota` 覆盖）；提交研究简报时**数据库事务级原子预扣 1 次**（防并发双花），任务成功归档后核销，任务失败 / 异常 / 投递失败 / 超时回收时**幂等自动退还 1 次**。同步与异步两条生成路径均受配额约束，并保留审计账本表 `brief_quota_ledger` 供后续接入付费充值/会员体系。
     - **策略与 Agent 预设 OTA 托管（禁止导入/导出/角色微调）**：可在云端维护者 OTA 发布的内置 3 套评分策略与内置 3 套 Agent 风格之间切换，**禁止导入、导出、角色微调（`custom_note` / `optional_model_override`）与重置接口**；同时后端 `GET` 响应对普通用户做**配方脱敏**（裁剪评分因子公式/阈值参数与 Agent 角色 Prompt 方法论/checklist，仅返回名称、简介、版本、权重展示标签与角色头衔），防止通过浏览器抓包导出核心配方。
   - **云端管理员（`role="admin"`，项目维护者）**：
     - 在系统设置统一配置**全站共享的平台大模型参数与 API Key**（AES-256-GCM 加密写入 `runtime_settings`，AAD 绑定 `"platform:llm_api_key"`）和**平台 Tushare Token**（AES-256-GCM 加密写入 `runtime_settings`，AAD 绑定 `"platform:tushare_token"`，向后兼容读取历史明文）。
     - 保留完整管理权限（不限简报次数、导入/导出与微调策略及 Agent 预设、运维预热与扫描、邀请码管理含自定义初始试用额度、**用户列表与额度调整 API/CLI/界面**）。

2. **模式 B：本地部署工作台（`FINSCOPE_AUTH_REQUIRED=false`）**
   - 内置 `LOCAL_OWNER_USER`（`role="admin"`），拥有与管理员等同的全套能力：自由导入/导出评分策略与 Agent 预设、6 角色微调、1~3 轮辩论深度与思考模式配置、**无研究简报次数限制**。
   - 不内置任何云端托管凭据，必须使用用户自己的 `LLM API Key` 与 `Tushare Token`（未填 Tushare Token 时保持现有免费数据源兜底，并在界面提示填写自有 Tushare Token 解锁完整数据）。

### 非目标（本轮不做）
- 不接入真实支付渠道（微信/支付宝/Stripe 回调），仅预留可扩展的配额字段与 `brief_quota_ledger` 账本结构。
- 不新增额外 Tushare 数据接口或修改确定性评分公式/Agent 辩论业务逻辑。
- 不改变既有自选股、归档简报、通知中心、SSE 任务流的租户隔离与 IDOR 防护契约。

---

## 2. 涉及目录与文件边界

### Phase 1（Codex 负责：后端、存储、Alembic 迁移、CLI、生产模板与后端测试）
- **允许修改 / 新增**：
  - `alembic/versions/0003_cloud_quota_and_dual_mode.py`（新增）
  - `src/finscope/config.py`
  - `src/finscope/storage/sqlite.py`
  - `src/finscope/storage/__init__.py`
  - `src/finscope/services/auth.py`
  - `src/finscope/services/runtime_settings.py`
  - `src/finscope/services/agent_strategies.py`
  - `src/finscope/services/strategy_shadow_diff.py`
  - `src/finscope/services/actions.py`
  - `src/finscope/api/schemas/auth.py`
  - `src/finscope/api/schemas/operations.py`
  - `src/finscope/api/routers/auth.py`
  - `src/finscope/api/routers/operations.py`
  - `src/finscope/api/routers/actions.py`
  - `src/finscope/workers/tasks.py`
  - `src/finscope/cli.py`
  - `.env.prod.example`
  - `docker-compose.prod.yml`
  - `tests/api/test_multi_tenant_isolation.py`
  - `tests/api/test_dual_mode_quota.py`（新增）
  - `tests/test_crypto_and_auth.py`
  - `tests/test_prod_deployment_artifacts.py`
- **禁止修改**：`web/**`、`pyproject.toml`、`requirements.txt`、`web/package.json`、锁文件、`docs/day8_test_evaluation_report.md`。

### Phase 2（Antigravity 负责：前端 `web/`、文档与联调验收）
- **允许修改 / 新增**：
  - `web/src/app/authStore.ts`
  - `web/src/types/api.ts`
  - `web/src/api/auth.ts`
  - `web/src/api/client.ts`
  - `web/src/api/parsers.ts`
  - `web/src/components/layout/AppShell.tsx`
  - `web/src/features/auth/RegisterPage.tsx`
  - `web/src/features/settings/SettingsPage.tsx`
  - `web/src/features/settings/AgentStrategyCard.tsx`
  - `web/src/features/settings/ScoringStrategyCard.tsx`
  - `web/src/features/settings/InviteCodesCard.tsx`
  - `web/src/features/settings/UserQuotasCard.tsx`（新增）
  - `web/src/features/research/WorkbenchPage.tsx`
  - `web/src/features/research/researchErrorPresentation.ts`
  - `web/src/features/operations/OperationsPage.tsx`
  - `web/src/styles/globals.css`
  - `web/src/**/*.test.ts` / `web/src/**/*.test.tsx`
  - `docs/specs/2026-12-22-dual-mode-cloud-quota-isolation.md`

---

## 3. 接口 / 数据契约（写死细节，不留模糊项）

### 3.1 配置与部署契约
1. `src/finscope/config.py` (`Settings`) 新增：
   - `default_trial_brief_quota: int = 5`
   - 环境变量：`FINSCOPE_DEFAULT_TRIAL_BRIEF_QUOTA`（默认 `"5"`），`__post_init__` 校验必须为非负整数（`>= 0` 且非 `bool`）。
2. `docker-compose.prod.yml` 的 `x-backend-env` 新增：
   - `FINSCOPE_DEFAULT_TRIAL_BRIEF_QUOTA: ${FINSCOPE_DEFAULT_TRIAL_BRIEF_QUOTA:-5}`
3. `.env.prod.example` 新增：
   - `FINSCOPE_DEFAULT_TRIAL_BRIEF_QUOTA=5`
   - **严格保留现有安全契约**：`.env.prod.example` 中**严禁出现 `LLM_API_KEY`**（`test_prod_deployment_artifacts.py` 强制校验；云端平台 LLM API Key 由管理员登录后在系统设置中提交并 AES-256-GCM 加密落库，不放模板明文）。

### 3.2 数据库与 Alembic 存储契约（SQLite + PostgreSQL 16 双引擎兼容）
> **跨方言 SQL 红线**：严禁在 `sqlite.py` 中使用 SQLite 专有标量 `MAX(0, col)`（PostgreSQL 中 `MAX()` 为聚合函数会报错）或 PostgreSQL 专有 `GREATEST()`；减法防负数统一使用 ANSI 标准 `CASE WHEN col > 0 THEN col - 1 ELSE 0 END`。

新增迁移 `alembic/versions/0003_cloud_quota_and_dual_mode.py`（`revision = "0003_cloud_quota_and_dual_mode"`, `down_revision = "0002_screener_v4_factors"`），并在 `SQLiteRepository._init_schema()` 同步建表与幂等 `PRAGMA table_info` 自动补列：

1. **`users` 表新增列**：
   - `brief_quota_total INTEGER NOT NULL DEFAULT 5 CHECK (brief_quota_total >= 0)`
   - `brief_quota_used INTEGER NOT NULL DEFAULT 0 CHECK (brief_quota_used >= 0)`
   - `brief_quota_reserved INTEGER NOT NULL DEFAULT 0 CHECK (brief_quota_reserved >= 0)`
   - `UserRecord` dataclass 新增字段：`brief_quota_total: int = 5`, `brief_quota_used: int = 0`, `brief_quota_reserved: int = 0`，并提供便捷属性 `brief_quota_remaining -> int`（`max(0, total - used - reserved)`）。
2. **`invite_codes` 表新增列**：
   - `initial_brief_quota INTEGER CHECK (initial_brief_quota IS NULL OR initial_brief_quota >= 0)`
   - `InviteCodeRecord` dataclass 新增字段：`initial_brief_quota: int | None = None`。
   - 兑换邀请码创建用户时：若 `invite.initial_brief_quota is not None` 则赋予该值，否则赋予 `default_trial_brief_quota`（默认 5），并在同事务写入一条 `brief_quota_ledger`（`reason="initial_trial"`, `delta=granted`, `reference_id=normalized_code`）。
3. **`research_jobs` 表新增列**：
   - `quota_state TEXT NOT NULL DEFAULT 'none' CHECK (quota_state IN ('none', 'reserved', 'consumed', 'refunded'))`
   - `ResearchJob` dataclass 新增字段：`quota_state: Literal["none", "reserved", "consumed", "refunded"] = "none"`。
4. **新增 `brief_quota_ledger` 表**：
   ```sql
   CREATE TABLE IF NOT EXISTS brief_quota_ledger (
       entry_id TEXT PRIMARY KEY,
       user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
       delta INTEGER NOT NULL,
       reason TEXT NOT NULL CHECK (reason IN ('initial_trial', 'reserve', 'consume', 'refund', 'admin_adjust')),
       reference_id TEXT,
       note TEXT NOT NULL DEFAULT '',
       actor_user_id TEXT,
       created_at TEXT NOT NULL
   )
   ```
   索引：`CREATE INDEX IF NOT EXISTS idx_brief_quota_ledger_user_created ON brief_quota_ledger(user_id, created_at DESC)`。

### 3.3 配额原子操作契约（`SQLiteRepository`）
1. **`create_research_job_with_quota(...)`**（异步模式云端普通用户原子预扣 + 建任务）：
   - 单事务内执行：
     1. 再次校验 `SELECT COUNT(*) FROM research_jobs WHERE user_id = ? AND status IN ('queued', 'running')`，超并发上限抛 `ValueError("too_many_active_jobs")`。
     2. 执行原子预扣：
        ```sql
        UPDATE users
        SET brief_quota_reserved = brief_quota_reserved + 1
        WHERE user_id = ? AND is_active = 1
          AND (brief_quota_used + brief_quota_reserved) < brief_quota_total
        ```
        若 `rowcount != 1`，回滚并抛 `ValueError("trial_quota_exhausted")`。
     3. 插入 `research_jobs(..., quota_state='reserved')`。
     4. 写入 `brief_quota_ledger(delta=-1, reason='reserve', reference_id=job_id)`。
2. **`settle_research_job_quota(job_id: str, *, outcome: Literal["consumed", "refunded"], note: str = "") -> bool`**（幂等核销/退还）：
   - 单事务内执行条件更新：
     ```sql
     UPDATE research_jobs
     SET quota_state = ?, updated_at = ?
     WHERE job_id = ? AND quota_state = 'reserved'
     ```
     若 `rowcount != 1`（说明 `quota_state` 为 `'none'`、已核销或已退还），直接返回 `False`（**绝对幂等，防 Worker 与超时回收竞态双退/双扣**）。
   - 若匹配成功：
     - `outcome == "consumed"`：
       ```sql
       UPDATE users
       SET brief_quota_reserved = CASE WHEN brief_quota_reserved > 0 THEN brief_quota_reserved - 1 ELSE 0 END,
           brief_quota_used = brief_quota_used + 1
       WHERE user_id = ?
       ```
       写 ledger：`delta=0, reason='consume', reference_id=job_id`。
     - `outcome == "refunded"`：
       ```sql
       UPDATE users
       SET brief_quota_reserved = CASE WHEN brief_quota_reserved > 0 THEN brief_quota_reserved - 1 ELSE 0 END
       WHERE user_id = ?
       ```
       写 ledger：`delta=1, reason='refund', reference_id=job_id`。
3. **同步模式预扣/核销/退还**（`reserve_brief_quota(user_id, reference_id)` / `consume_reserved_brief_quota(user_id, reference_id)` / `refund_reserved_brief_quota(user_id, reference_id)`）：
   - 供 `POST /api/v1/stocks/{ts_code}/research-runs?async_mode=false` 云端普通用户调用；通过 `brief_quota_ledger` 检查幂等，或在 `try/finally` 中确保无论正常失败还是未捕获异常均退还预扣额度。
4. **`adjust_user_brief_quota(user_id, *, delta=None, set_total=None, actor_user_id, note="") -> UserRecord`**：
   - `delta` 与 `set_total` 二选一；`new_total` 必须 `>= brief_quota_used + brief_quota_reserved`（否则抛 `ValueError("quota_below_consumed")` → HTTP `422`）。
   - 写入 `brief_quota_ledger(delta=new_total - old_total, reason='admin_adjust', actor_user_id=actor_user_id, note=note)`。
5. **`list_users(limit=200) -> list[UserRecord]`**：按 `created_at DESC` 返回用户列表（不含密码输出给 DTO）。

### 3.4 平台凭证托管与 `resolve_effective_settings` 契约
1. **平台密钥加密（`runtime_settings.py`）**：
   - 新增 `encrypt_platform_secret(raw_value, *, settings, key_name)` / `decrypt_platform_secret(stored_value, *, settings, key_name)`：
     - `aad = f"platform:{key_name}"`（`llm_api_key` -> `"platform:llm_api_key"`，`tushare_token` -> `"platform:tushare_token"`）。
     - 若 `settings.master_encryption_key` 已配置，写入时使用 AES-256-GCM 加密；读取时若 `is_encrypted_secret(val)` 则解密，否则兼容返回历史明文（保证生产环境已保存的 `tushare_token` 无缝升级）。
2. **`resolve_effective_settings(base, repository, *, user_id=DEFAULT_LOCAL_USER_ID, user_role=None)`**：
   - **情形 1：本地模式（`not base.auth_required` 或 `user_id == DEFAULT_LOCAL_USER_ID`）**
     - 保持现有行为：`effective_base = base`，合并 `runtime_settings` + `user_settings`，使用本地密钥与全部本地覆盖项。
   - **情形 2：云端模式（`base.auth_required=True` 且 `user_id != DEFAULT_LOCAL_USER_ID`）**
     - 解析角色：优先使用传入的 `user_role`，未传时通过 `repository.get_user_by_id(user_id)` 查询（查不到默认按 `"user"` 从严处理）。
     - **平台全局字段来源**：`tushare_token`、`llm_enabled`、`llm_base_url`、`llm_model`、`llm_api_key`、`llm_timeout_seconds`、`llm_thinking_mode`、`llm_debate_rounds` 均来自 `runtime_settings`（平台全局托管，解密 `platform:llm_api_key` 与 `platform:tushare_token`），未在 `runtime_settings` 中显式覆盖时沿用 `base` 默认值（注意：`.env.prod` 中 `FINSCOPE_LLM_ENABLED="false"` 且无 `LLM_API_KEY`，因此管理员未在平台配置前 `can_use_llm == False`）。
     - **云端管理员（`role == "admin"`）**：额外叠加其 `user_settings` 中的 `agent_strategy_pack_id`、`scoring_strategy_id`（以及 `AgentStrategyService` 允许其使用自己的 `role_overrides` / 自定义包）。
     - **云端普通用户（`role == "user"`）**：
       - **严格忽略** `user_settings` 中的 `llm_api_key`、`llm_base_url`、`llm_model`、`llm_enabled`、`llm_timeout_seconds`、`llm_thinking_mode`、`agent_role_overrides_json`、`agent_custom_strategy_packs_json`。
       - **仅允许叠加以下 3 项用户偏好**：
         1. `llm_debate_rounds`：若用户在 `user_settings` 设置了有效整数，强制钳位到 `1..2`；否则取 `min(2, platform.llm_debate_rounds)`。
         2. `agent_strategy_pack_id`：若为内置 pack 则生效，否则回退 `institutional_balanced`。
         3. `scoring_strategy_id`：若为内置策略则生效，否则回退 `attention_v4_a_share_balanced`。
3. **云端管理员写平台配置（`POST /api/v1/operations/runtime-config`）**：
   - 当 `settings.auth_required=True` 且 `user.is_admin=True`：
     - 将所有提交的 LLM 字段（含加密后的 `platform:llm_api_key`）与 `tushare_token`（含加密后的 `platform:tushare_token`）写入全局 `runtime_settings`，刷新 `request.app.state.settings` 与 `warmup_coordinator._settings`。
   - 当 `settings.auth_required=True` 且 `not user.is_admin`：
     - 检查是否触碰禁止字段（除 `llm_debate_rounds` 外的任何非空/True 字段）：若触碰，抛出 `AuthError("admin_required", "云端模式下模型与数据源凭证由平台统一托管，普通用户仅可调整辩论轮次（1~2 轮）。", status_code=403)`。
     - 若 `payload.llm_debate_rounds is not None` 且 `payload.llm_debate_rounds > 2`：抛出 `AuthError("debate_rounds_restricted", "云端体验版仅支持选择 1 轮或 2 轮多空辩论。", status_code=403)`。
     - 合法的 `llm_debate_rounds in {1, 2}` 写入 `user_settings(user.user_id, {"llm_debate_rounds": str(payload.llm_debate_rounds)})`。
   - `POST /api/v1/operations/runtime-config/test-llm`：改为 `Depends(require_admin)`（云端普通用户返回 `403 admin_required`，本地模式与云端管理员正常使用）。
   - `POST /api/v1/operations/runtime-config/test-tushare`：保持 `Depends(require_admin)`。

### 3.5 HTTP API DTO 与脱敏契约

#### A. 认证与用户额度路由（`src/finscope/api/schemas/auth.py` & `routers/auth.py`）
1. **`BriefQuotaDTO`**（新增）：
   ```python
   class BriefQuotaDTO(BaseModel):
       model_config = ConfigDict(frozen=True)
       total: int
       used: int
       reserved: int
       remaining: int | None  # None when unlimited=True
       unlimited: bool
   ```
   - 本地模式或 `role="admin"`：`BriefQuotaDTO(total=0, used=0, reserved=0, remaining=None, unlimited=True)`。
   - 云端 `role="user"`：`BriefQuotaDTO(total=u.brief_quota_total, used=u.brief_quota_used, reserved=u.brief_quota_reserved, remaining=u.brief_quota_remaining, unlimited=False)`。
2. **`AuthModeDTO`**（扩展，向后兼容）：
   - 原有：`auth_required: bool`, `registration_mode: Literal["invite_only"] = "invite_only"`
   - 新增：`deployment_mode: Literal["local", "cloud"]`（`"cloud"` if `auth_required` else `"local"`），`default_trial_brief_quota: int`。
3. **`UserProfileDTO`**（扩展）：
   - 原有：`user_id`, `email`, `display_name`, `role`
   - 新增：`brief_quota: BriefQuotaDTO`
   - `GET /api/v1/auth/me`、`POST /auth/login`、`POST /auth/register`、`POST /auth/refresh` 全部返回实时 `brief_quota`；`GET /auth/me` 在 `auth_required=True` 时只读查询 `users` 表获取最新配额（且若账号已停用返回 `403 account_disabled`）。
4. **`InviteCreateRequest` & `InviteCodeDTO`**（扩展）：
   - `InviteCreateRequest` 新增：`initial_brief_quota: int | None = Field(default=None, ge=0, le=1000)`
   - `InviteCodeDTO` 新增：`initial_brief_quota: int | None = None`
5. **管理员用户额度管理路由（新增，`require_admin`）**：
   - `GET /api/v1/auth/users`（严格只读 GET）→ `ApiEnvelope[UserListDTO]`，每项包含 `user_id`, `email`, `display_name`, `role`, `is_active`, `invited_by_code`, `created_at`, `last_login_at`, `brief_quota: BriefQuotaDTO`。
   - `POST /api/v1/auth/users/{user_id}/quota` → 请求体 `UserQuotaAdjustRequest(delta: int | None = Field(default=None, ge=-1000, le=1000), set_total: int | None = Field(default=None, ge=0, le=10000), note: str = Field(default="", max_length=120))`（必须二选一且 `delta != 0`，否则 `422`）→ 返回 `ApiEnvelope[UserAdminSummaryDTO]`；用户不存在返回 `404`；调低至小于已用+预扣返回 `422`。

#### B. 运行时配置路由（`GET/POST /api/v1/operations/runtime-config`）
`RuntimeConfigDTO` 保留原有全部字段（确保本地模式与现有测试无缝兼容），并新增：
- `deployment_mode: Literal["local", "cloud"] = "local"`
- `llm_managed_by_platform: bool = False`
- `max_debate_rounds: int = 3`
- `can_manage_credentials: bool = True`
- `can_customize_strategies: bool = True`
- `llm_api_key_source: Literal["saved", "env", "platform", "unset"]`
- `brief_quota: BriefQuotaDTO | None = None`

**云端普通用户（`auth_required=True and not user.is_admin`）的脱敏投影**：
- `deployment_mode = "cloud"`
- `llm_managed_by_platform = True`
- `max_debate_rounds = 2`
- `can_manage_credentials = False`
- `can_customize_strategies = False`
- `llm_enabled = bool(effective.can_use_llm)`（表达云端简报服务是否已就绪）
- `llm_base_url = ""`（不暴露上游服务商地址）
- `llm_model = "云端托管模型"`（不暴露上游具体模型名）
- `has_llm_api_key = bool(effective.has_llm_api_key)`
- `llm_api_key_masked = None`（**严禁返回任何密钥掩码**）
- `llm_api_key_source = "platform" if effective.has_llm_api_key else "unset"`
- `llm_debate_rounds = min(2, max(1, effective.llm_debate_rounds))`
- `has_tushare_token = False`, `tushare_token_masked = None`, `tushare_token_source = "unset"`
- `presets = []`
- `brief_quota = <实时用户额度>`

#### C. Agent 预设与评分策略路由（写权限封锁 + 读接口配方脱敏）
1. **`AgentStrategiesDTO` 新增能力位**：
   - `can_customize: bool = True`
   - `can_export: bool = True`
   - `ota_managed: bool = False`
   - 当 `auth_required=True and not user.is_admin`：
     - `can_customize = False`, `can_export = False`, `ota_managed = True`
     - `role_overrides = {}`
     - `packs` 仅包含 `builtin == True` 的策略包
     - 每个 `pack.roles[role_name]` 仅保留 `role_name` 与 `persona_title`，以下配方字段全部清空：`methodology=""`, `checklist=[]`, `debate_stance_rules=""`, `evidence_priorities=[]`, `invalidation_focus=""`, `optional_model_override=None`
     - `POST /agent-strategies/import` → `403 admin_required`
     - `POST /agent-strategies/reset` → `403 admin_required`
     - `POST /agent-strategies/active`：若 `payload.role_overrides is not None` → `403 admin_required`；若 `payload.pack_id` 非内置（自定义）→ `403 admin_required`（不存在则 `422`）；合法内置 `pack_id` 返回 `200` 及脱敏后的投影。
     - `ActionService` 在云端普通用户生成简报时构造 `AgentStrategyService(..., allow_custom=False)`，彻底忽略任何遗留自定义包与角色微调。
2. **`ScoringStrategiesDTO` 新增能力位**：
   - `can_customize: bool = True`
   - `can_export: bool = True`
   - `ota_managed: bool = False`
   - 当 `auth_required=True and not user.is_admin`：
     - `can_customize = False`, `can_export = False`, `ota_managed = True`
     - `registered_calculators = []`
     - `strategies` 仅包含 `builtin == True` 的策略
     - 每个策略保留 `strategy_id`, `version`, `policy_version`, `display_name`, `description`, `changelog`, `style`, `builtin`, `fingerprint`, `weights`（仅高层权重百分比用于卡片展示），以下内部配方字段全部清空：`factors=[]`, `event_modifier={}`, `rating_thresholds={}`, `coverage_caps={}`, `neutral_anchor=50.0`, `deep_research_threshold=0.0`, `risk_penalty_max=0.0`, `hard_risk_policy_version=""`
     - `POST /scoring-strategies/import` → `403 admin_required`（已有）
     - `POST /scoring-strategies/activate` → 自定义策略返回 `403 admin_required`（已有），内置策略返回 `200` 及脱敏后的投影。

#### D. 研究简报生成与额度闭环（`POST /api/v1/stocks/{ts_code}/research-runs` & Workers）
校验顺序严格如下（前置失败**绝不扣额度**）：
1. 标的存在校验（不存在 → `404`）
2. 大模型可用校验（`not actions.settings.can_use_llm` → `ActionOutcome("research", "unavailable", "llm_not_configured")`）
3. 并发在途任务上限校验（仅 `async_mode=true`；超限 → `429 too_many_active_jobs`）
4. **仅对云端普通用户（`settings.auth_required and not user.is_admin`）执行额度原子预扣**：
   - 额度不足 → 抛出 `AuthError("trial_quota_exhausted", "免费试用研究简报次数已用完，请联系管理员获取更多额度，或使用本地部署工作台配合自有 API Key 无限生成。", status_code=403)`。
   - **异步模式**：使用 `create_research_job_with_quota` 在单事务内原子预扣并创建 `quota_state='reserved'` 任务；若后续 `run_research_job_task.apply_async(...)` 或线程启动抛异常，捕获后立即 `settle_research_job_quota(job_id, outcome="refunded")` 并将 job 标为 `failed` 后向上抛出。
   - **任务完成回调**：
     - `_run_async_research_job`（线程模式）与 `execute_research_job`（Celery 模式）：`status == "succeeded"` 时调用 `settle_research_job_quota(job_id, outcome="consumed")`；任意非成功结果或异常路径调用 `settle_research_job_quota(job_id, outcome="refunded")`。
     - `recover_stale_research_jobs`（超时回收）：标记超时失败时调用 `settle_research_job_quota(job.job_id, outcome="refunded")`。
   - **同步模式（`async_mode=false`）**：对云端普通用户先 `reserve_brief_quota`，执行成功调用 `consume_reserved_brief_quota`，失败或异常调用 `refund_reserved_brief_quota`。
5. `describe_research_error`（`runtime_settings.py`）补充 `"trial_quota_exhausted"` 的中文说明。

#### E. CLI 运维命令（`src/finscope/cli.py`）
1. `create-invite` 新增可选参数：`--brief-quota <int>`（默认 `None`，表示跟随 `FINSCOPE_DEFAULT_TRIAL_BRIEF_QUOTA`），JSON 输出增加 `initial_brief_quota`。
2. 新增子命令 `grant-quota`：
   - `--email <email>`（必填）
   - `--add <int>` 与 `--set-total <int>`（互斥必填组）
   - `--note <str>`（默认 `""`）
   - 输出调整后的 `user_id`, `email`, `brief_quota` JSON。

---

## 4. FinScope 硬性红线核对
- [ ] **数据源可溯源**：不改变任何行情/财报/公告/风险的来源审计与时间边界逻辑
- [ ] **缺失即“未覆盖”**：本地模式未配置 Tushare Token 仍保持免费源兜底与透明未覆盖标注，不把缺失当作无风险
- [ ] **读写边界**：`GET /auth/me`、`GET /auth/users`、`GET /operations/runtime-config`、`GET /operations/agent-strategies`、`GET /operations/scoring-strategies` 严格只读，不触发外部 Provider、LLM 或写库
- [ ] **计算与安全**：确定性评分不依赖 LLM；不泄露 `.env`、不向 `VITE_*` 写入密钥；平台 LLM Key 与 Tushare Token 在云端采用 AES-256-GCM 加密存储且绝不向普通用户泄露任何掩码或配方细节；`.env.prod.example` 不含 `LLM_API_KEY`；Compose 校验带 `--no-interpolate --quiet`

---

## 5. 验收标准（Windows PowerShell 5.1，禁止 `&&`）

### Phase 1（Codex 交付验收）
- [ ] 全量后端测试通过（含更新后的多租户隔离、加密认证、生产部署契约与新增双模式配额测试）：
  `.venv\Scripts\python -m pytest --basetemp="$env:TEMP\finscope-pytest" -q`
- [ ] 定向双模式与配额测试覆盖以下全部路径：
  1. 云端管理员配置平台 LLM API Key（验证 `runtime_settings` AES-256-GCM 密文存储）与 Tushare Token 后，普通用户无需自填任何密钥即可读取 `llm_enabled=True` 且响应无任何密钥/掩码/Base URL/配方泄漏；
  2. 云端普通用户仅允许修改 `llm_debate_rounds` 为 `1` 或 `2`，提交 `3` 返回 `403 debate_rounds_restricted`，提交 `llm_api_key`/`llm_model`/`llm_base_url`/`llm_enabled`/`tushare_token` 或调用 `test-llm`/`test-tushare` 均返回 `403 admin_required`；
  3. 云端普通用户 `GET /agent-strategies` 与 `GET /scoring-strategies` 仅返回内置项且剥离 Prompt 方法论/因子公式细节；`POST /agent-strategies/import`、`POST /agent-strategies/reset`、`POST /agent-strategies/active`（携带 `role_overrides` 或非内置 `pack_id`）、`POST /scoring-strategies/import`、`POST /scoring-strategies/activate`（自定义）均返回 `403 admin_required`；
  4. 免费试用配额：默认 5 次 + 邀请码自定义 `initial_brief_quota` 覆盖 + 并发提交防超发（剩余 1 次并发 2 请求仅 1 次成功、另 1 次 `403 trial_quota_exhausted`）+ 成功核销 + 失败退还 + `recover_stale_research_jobs` 超时回收幂等退还 + 同步模式失败退还；
  5. 管理员 `GET /auth/users`、`POST /auth/users/{user_id}/quota`（增减/设总额/边界校验）与 CLI `create-invite --brief-quota`、`grant-quota` 正常；
  6. 本地模式（`auth_required=False`）保持完整管理员能力、不限次数、支持 1~3 轮辩论、自由导入导出与角色微调、必须使用本地自身密钥。
- [ ] `docker compose -f docker-compose.prod.yml config --no-interpolate --quiet` 返回 0，且 `git diff --check` 无错误。

### Phase 2（Antigravity 前端验收）
- [ ] 前端静态检查、单测、lint 与构建全部通过：
  `Set-Location web; npm run typecheck; npm test -- --run; npm run lint; npm run build; Set-Location ..`
- [ ] 前端单测覆盖：
  1. 云端普通用户设置页：显示剩余免费试用次数、云端服务状态、1~2 轮辩论选择器，内置策略/Agent 风格切换；**不渲染** API Key/Base URL/模型/Tushare 表单、导入/导出按钮、6 角色微调面板与运维入口；
  2. 云端管理员设置页：显示全站托管大模型与 Tushare 配置、邀请码（含自定义试用额度）、新增用户额度管理卡片（查看与调整额度）；
  3. 本地部署工作台设置页：显示本地模式说明、完整自有凭证与导入/导出/角色微调能力；
  4. 研究工作台：云端普通用户展示剩余次数、确认弹窗提示预扣与失败退还、额度耗尽提示及 `trial_quota_exhausted` 错误映射；
  5. 运维页：云端普通用户访问 `/operations` 展示只读/权限限制提示。

---

## 6. 实施与交接记录（完成后由执行方填写）

### Phase 1（Codex · 后端与迁移）
- **修改 / 新增文件**：`.env.prod.example`、`docker-compose.prod.yml`、`alembic/versions/0003_cloud_quota_and_dual_mode.py`、`src/finscope/config.py`、`src/finscope/cli.py`、`src/finscope/storage/sqlite.py`、`src/finscope/services/auth.py`、`src/finscope/services/runtime_settings.py`、`src/finscope/services/agent_strategies.py`、`src/finscope/services/strategy_shadow_diff.py`、`src/finscope/services/actions.py`、`src/finscope/api/schemas/auth.py`、`src/finscope/api/schemas/operations.py`、`src/finscope/api/routers/auth.py`、`src/finscope/api/routers/operations.py`、`src/finscope/api/routers/actions.py`、`src/finscope/workers/tasks.py`、`tests/api/test_multi_tenant_isolation.py`、`tests/api/test_dual_mode_quota.py`、`tests/test_crypto_and_auth.py`、`tests/test_prod_deployment_artifacts.py`
- **执行命令与真实结果**：
  - Codex 全量 `.venv\Scripts\python -m pytest --basetemp="$env:TEMP\finscope-pytest" -q`：`687 passed`
  - Antigravity 复验定向 `pytest`（6 个核心测试文件）：`33 passed`
  - `docker compose -f docker-compose.prod.yml config --no-interpolate --quiet`：`exit 0`
  - `git diff --check`：`exit 0`
- **对外接口 / 数据结构 / 配置变更**：
  - 数据库迁移升级至 `0003_cloud_quota_and_dual_mode`（新增 `users` 额度列、`invite_codes.initial_brief_quota`、`research_jobs.quota_state` 与 `brief_quota_ledger` 表）；任务终态与额度核销/退还在同一数据库事务内原子完成。
  - 新增 `GET /api/v1/auth/users`、`POST /api/v1/auth/users/{user_id}/quota`；扩展 `/auth/mode`、`/auth/me`、登录/注册/刷新、`/auth/invites`、`/operations/runtime-config`、`/operations/agent-strategies`、`/operations/scoring-strategies` 与 CLI `create-invite --brief-quota` / `grant-quota`。
  - `.env.prod.example` 与 `docker-compose.prod.yml` 新增 `FINSCOPE_DEFAULT_TRIAL_BRIEF_QUOTA=5`。
- **遗留风险 / 待确认项**：本机无运行中的 Docker Engine，尚未在真实 PostgreSQL 16 实例与 Celery Broker 上联调；云端部署时需执行 `alembic upgrade head` 升级至 `0003_cloud_quota_and_dual_mode`（`docker-compose.prod.yml` 的 `api` 启动命令已自动执行 `alembic upgrade head`）。

### Phase 2（Antigravity · 前端 `web/`）
- **修改 / 新增文件**：`web/src/app/authStore.ts`、`web/src/App.tsx`、`web/src/types/api.ts`、`web/src/api/auth.ts`、`web/src/api/client.ts`、`web/src/api/parsers.ts`、`web/src/components/layout/AppShell.tsx`、`web/src/features/auth/RegisterPage.tsx`、`web/src/features/settings/SettingsPage.tsx`、`web/src/features/settings/AgentStrategyCard.tsx`、`web/src/features/settings/ScoringStrategyCard.tsx`、`web/src/features/settings/InviteCodesCard.tsx`、`web/src/features/settings/UserQuotasCard.tsx`（新增）、`web/src/features/research/WorkbenchPage.tsx`、`web/src/features/research/researchErrorPresentation.ts`、`web/src/features/operations/OperationsPage.tsx`、`web/src/styles/globals.css`、`web/src/features/auth/authFlow.test.tsx`、`web/src/features/research/researchErrorPresentation.test.ts`、`web/src/features/operations/operations.test.tsx`、`web/src/features/research/workbenchArchive.test.tsx`、`web/src/features/settings/SettingsPage.test.tsx`
- **执行命令与真实结果**：
  - `npm run typecheck`：`exit 0`
  - `npm test -- --run`（全量 38 个测试文件 / 160 项测试）：全部通过
  - `npm run lint`（`--max-warnings=0`）：`exit 0`
  - `npm run build`（`tsc -b && vite build`）：`exit 0`
  - `git diff --check`：`exit 0`

### Phase 3（Codex · 独立只读二级 Code Review）
- **第一轮审查**：发现 3 项 Blocker（`deps.py` 旧 JWT 未查库校验停用/降权、异步 Worker 重复领取与超时后迟到归档/通知失败退款竞态、`WorkbenchPage.tsx` 换号乱序 `/auth/me` 覆盖）与 2 项前端建议（重进工作台刷新退还额度、`parsers.ts` 校验收紧）。
- **修复与第二轮复核**：全部 3 项 Blocker 与首轮建议修复完毕并补充前后端回归测试（后端全量 `pytest` 增至 **694 passed**）；Codex 第二轮独立复核结论 **`Blocker 无，通过合并门禁`**；二轮 2 项细微建议（`TushareCredentialSource` 类型收窄、卸载时递增请求序号）亦已一并落实并复验通过。
