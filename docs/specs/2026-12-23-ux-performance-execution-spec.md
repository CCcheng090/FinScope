# Spec: FinScope 用户体验与性能优化分批实施规格（R1 → R2 → R3）

> 依据：[2026-12-23-finscope-ux-performance-plan.md](file:///D:/Antigravity工程/mini项目/docs/specs/2026-12-23-finscope-ux-performance-plan.md)（基线提交 `60cf28f`）
> 已确认的负责人决策：
> 1. 顺序执行 **R1（P0 计时日志 + SSE 实时推送）→ R2（P1 前端拆包与懒加载）→ R3（P1 多 Agent 输入裁剪 + 补全共享截止时间）**，每批离线回归 + Codex 二级 Review 闭环，未经明确授权不自动提交或部署。
> 2. 云端新用户默认辩论深度**保持现行 2 轮标准模式**（用户可在设置页自选 1~2 轮），不改动既有额度与权限边界。
> 3. 本轮 SSE 直接消费现有 `job` 事件契约（零 Schema 变更、零 DB 迁移），扩展细化字段留待下一批。

---

## 1. 基线记录（提交 `60cf28f`）

- 后端测试基线：`694 passed`
- 前端构建基线（`web/dist/assets/`）：
  - 主入口脚本 `index-gprlX9bw.js`：`1,480,220 B`（原始）/ `~468 KB`（gzip；线上实测压缩传输 `487,038 B`）
  - 样式 `index-rbswwdLr.css`：`54,668 B`
  - 图表懒包 `lightweight-charts.production-zGK-ngBQ.js`：`173,204 B`
  - 背景纹理 `finscope-obsidian-prism-DkA8m_tr.webp`：`58,088 B`
- 线上实测基线：6 份真实简报端到端均值 `70.65s`（最慢 `102.05s`），每 2.5s 客户端轮询。

---

## 2. 批次 R1（P0）：生成链路分阶段计时日志 + 前端实时进度 SSE 与断线恢复

### 2.1 R1 后端范围（Codex 负责）
- **允许修改 / 新增**：
  - `src/finscope/services/research_telemetry.py`（新增：无依赖结构化计时日志与 `ContextVar` 关联上下文）
  - `src/finscope/workers/tasks.py`
  - `src/finscope/services/actions.py`
  - `src/finscope/graph/live.py`
  - `src/finscope/agents/llm_nodes.py`
  - `src/finscope/api/routers/actions.py`
  - `src/finscope/api/routers/research.py`
  - `tests/api/test_research_stream_telemetry.py`（新增）
- **禁止修改**：`web/**`、`alembic/**`、`pyproject.toml`、`requirements.txt`、锁文件、Docker/Nginx/Caddy 配置、`docs/day8_test_evaluation_report.md`。

#### R1 后端硬性契约
1. **结构化分阶段日志（不建表、不改对外响应 Schema）**：
   - 统一 logger 名：`finscope.research.telemetry`，以 JSON 文本记录安全摘要事件，用 `job_id`（异步）或 `sync_ref`（同步）关联整条时间线，携带 `ts_code`、`deployment_mode`、`requested_debate_rounds`、`strategy_version`。
   - **单调时钟与并行口径**：所有 `duration_ms` 使用 `time.perf_counter()` / `time.monotonic()` 计算；并行阶段（3 领域分析师、每轮多空双方）必须分别记录**单分支耗时**与**阶段墙钟耗时**（从首个分支启动到最后必需分支结束），严禁将并发分支耗时简单相加。
   - **Token 用量口径**：从 OpenAI 兼容响应 `response.usage` 安全提取 `input_tokens`、`output_tokens`、`total_tokens`；缺失时必须记为 `None`（JSON `null`），**严禁填 `0`**。
   - **最小事件集合**：
     - `job_claimed`：`job_id`, `claim_result` (`claimed` / `skipped_duplicate`), `queue_wait_ms`, `backend` (`celery` / `thread`)
     - `enrichment_summary`：`domains`（`daily`/`financial`/`market`/`soft_risk` 各域 `cache_hit`, `duration_ms`, `timed_out`, `ok`）, `recalc_ms`, `total_ms`
     - `context_built`：`money_flow_ms`, `context_ms`, `source_count`, `cache_state`
     - `workflow_branch_completed`：`stage`, `role`, `debate_round`, `duration_ms`, `outcome`
     - `workflow_stage_completed`：`stage`（`analysts_stage`, `debate_round_1`..`3`, `synthesis_stage`, `audit_stage`）, `wall_duration_ms`, `branch_count`, `slowest_role`
     - `debate_moderator_decision`：`completed_round`, `max_debate_rounds`, `debate_continue`, `stopped_reason`
     - `llm_call_completed`：`stage`, `role`, `model`, `strategy_version`, `attempt`, `duration_ms`, `input_tokens`, `output_tokens`, `total_tokens`, `finish_reason`, `json_fallback_used`, `error_category`
     - `llm_validation_outcome`：`role`, `attempt`, `passed`, `error_category`, `degraded_fields`, `citation_check_passed`
     - `archive_committed`：`archive_ms`, `notification_ms`, `notification_ok`, `outcome`
     - `job_completed`：`status`, `error_code`, `total_exec_ms`, `publish_ms`
     - `job_stale_recovered`：`job_id`, `stale_minutes`, `error_code`
   - **故障隔离与严格脱敏**：日志发射包裹在 `try/except Exception: pass` 中，写日志异常绝不改变任务状态或额度结算；日志中严禁出现密钥、Token、`Authorization` 头、用户邮箱/密码/个人配置、证据摘要正文、完整提示词或原始异常响应。
2. **SSE 后端可靠性加固（`src/finscope/api/routers/research.py`）**：
   - `GET /api/v1/research-runs/jobs/{job_id}/stream` 保持既有 `event: job` 与 `: keep-alive` 契约，不增改破坏性字段。
   - 若 `pubsub.get_message(...)` 在流式订阅期间抛出 Redis 异常，立即捕获并安全关闭 `pubsub`，置空后无缝降级至 1 秒数据库轮询兜底（不中断前端 SSE 连接）。
   - 保持严格鉴权（未登录 `401`、停用 `403`、跨租户 `404`）、终态即刻退出、单调终态不回退（已推送终态后忽略乱序非终态消息）。

### 2.2 R1 前端范围（Antigravity 负责）
- **允许修改 / 新增**：
  - `web/src/api/client.ts`（导出复用 Bearer + 401 单次刷新底层的 `fetchWithAuthRetry` / `resolveApiUrl`）
  - `web/src/api/researchStream.ts`（新增：基于 `fetch` + `ReadableStream` + `TextDecoder({ stream: true })` 的 SSE 客户端）
  - `web/src/hooks/useResearchJobStream.ts`（新增：SSE 订阅、快照恢复、1/2/4s 退避重连、3 次失败降级 2.5s 轮询、刷新恢复在途任务、换号中止与终态单调防护）
  - `web/src/features/research/WorkbenchPage.tsx`（接入实时进度 Hook，展示阶段、累计已用秒数与可自由离开提示）
  - `web/src/styles/globals.css`
  - `web/src/api/researchStream.test.ts`（新增）、`web/src/hooks/useResearchJobStream.test.tsx`（新增）、更新 `web/src/features/research/workbenchArchive.test.tsx`
- **硬性契约**：
  - 绝不把 Access Token 放进 URL 查询参数，仅通过 `Authorization: Bearer` 请求头传输。
  - 正常 SSE 连接期间，对该任务的 `GET /research-runs/jobs/{job_id}` 轮询次数必须为 **0**。
  - 断流/超时先拉快照，仍在途则按 `1000ms -> 2000ms -> 4000ms` 退避重连，连续 3 次失败后自动回退 2.5s 轮询。
  - 401 最多静默刷新一次；403/404 立刻停止订阅且不泄露他人任务。
  - 页面刷新/重进工作台自动调用 `GET /api/v1/research-runs/jobs?ts_code=...` 找回本人在途任务并接续订阅；切换账号/退出立即 `AbortController.abort()` 并丢弃旧会话迟到事件。
  - 仅在用户明确点击确认时触发 `POST /stocks/{ts_code}/research-runs?async_mode=true`，断线/刷新/重试绝不重发 POST。

---

## 3. 批次 R2（P1）：前端路由拆包、导出懒加载、空闲预取与受控恢复（Antigravity 负责）

- **允许修改 / 新增**：
  - `web/src/App.tsx`（全路由 `React.lazy` + `Suspense` 骨架屏 + 受控单次 chunk 加载失败恢复 `RouteChunkErrorBoundary`）
  - `web/src/features/research/ArchivePage.tsx`（将 `htmlReport` 下载与 `BriefReportPreviewModal` 预览改为按需 `import()`）
  - `web/src/utils/prefetch.ts`（新增：弱网/省流量检测 + `requestIdleCallback` 空闲预取，仅预取静态 JS chunk，严禁触发任何 API 写/刷新）
  - `web/src/features/auth/LoginPage.tsx` / `web/src/components/layout/PrimaryNav.tsx`（登录后空闲预取选股榜，悬停/聚焦工作台导航按需预取工作台 chunk）
  - `web/vite.config.ts`（按自然拆包结果做最小化 `manualChunks` 调优，避免单包膨胀或重复依赖）
  - `web/src/app/routes.test.tsx` 及新增拆包/恢复单测
- **目标与门禁**：
  - 对比拆包前后 `web/dist/assets/` 清单，首屏必需主脚本压缩传输量从 `487 KB`（~468 KB gzip）降至 **≤300 KB**（力争 ≤200 KB），且必需总传输量不因过度碎片化而上升。
  - 旧标签页动态模块加载失败时，允许至多一次受控恢复（`sessionStorage` 防无限刷新循环），保留 URL 与未提交上下文。
  - **不新增 npm 依赖，不改 `web/package.json` 或锁文件**。

---

## 4. 批次 R3（P1）：多 Agent 输入裁剪、精准重试计数与补全共享截止时间（Codex 负责）

- **允许修改 / 新增**：
  - `src/finscope/agents/llm_nodes.py`
  - `src/finscope/agents/evidence_packet.py`
  - `src/finscope/services/actions.py`
  - `src/finscope/graph/live.py`
  - `tests/test_r3_agent_speedup_replay.py`（新增：固定冻结输入离线对照实验与质量底线回归）
- **禁止修改**：`web/**`、确定性评分公式（`research/scoring.py` / `research/risk_checks.py`）、`alembic/**`、依赖锁文件。

#### R3 硬性契约与质量底线
1. **分角色输入裁剪（不降低证据完整性与可溯源性）**：
   - **技术分析师**：保留 `technical_research_packet` 完整统计窗口、资金流与缺失标记；对附带的大量逐日 `daily` 原始行情 `SourceReference`，在提示词 `sources` 列表内去重/精简冗余描述（仅保留首尾锚点与近 5 日关键行情摘要，其余仍保留在 `allowed_source_ids` 或通过精简摘要映射），避免 65 条日线文本在 5 次 LLM 调用中反复倾倒。
   - **基本面分析师**：保留报告期、口径、异常值、同业分位与缺失标志，去除重复元数据。
   - **新闻分析师**：合并同源完全重复的事件文本，**严格保留互相冲突或不同日期/类型的证据**与原文时间/来源编号。
   - **多空双方（Opening / Rebuttal）**：`rebuttal` 轮次复用已分配的 `S` / `C` 别名与精炼上游主张，不再每轮重发长篇未引用日线原文，聚焦争议焦点与反证。
   - **综合 Agent（`research_manager`）**：精简 `event` 与 `sources` 中的冗余背景字段（仅传被引用来源与领域事实包精简摘要，为 `executive_brief` 与 `debate_verdict` 留足输出预算），同时保持所有 `S` / `C` 别名与 `scorecard_boundary` 100% 完整。
   - **离线回放目标**：固定冻结样例（模拟真实 65 日线 + 财报 + 估值 + 公告/新闻 + 2 轮辩论）前后对照，**总输入字符 / 估算 Token 减少 20%–35%**，且确定性分数、硬风险、日期边界、未覆盖标注、结构化校验通过率与有效引用率 100% 无退化。
2. **数据补全共享截止时间（`src/finscope/services/actions.py`）**：
   - `_enrich_stock_before_research` 将原逐项 `fut.result(timeout=18.0)`（最坏 4×18s=72s）改为从并行提交起计的**共享截止时间**（默认总预算 `18.0s`，使用 `time.monotonic()` 计算每项剩余等待时间），并为已启动但超时的域记录 `timed_out=True` 到 `enrichment_summary`；确保迟到后台线程**不会**在快照冻结后污染本次简报的确定性输入（已冻结的 scorecard 与缓存读取保持隔离）。
3. **分类重试计数与质量保护**：
   - 保持现有重试上限（不无限制重试、只重试失败节点），对 `connection_failed`、`rate_limited`、`token_truncated`、`json_invalid`、`schema_invalid`、`source_reference_invalid`、`claim_reference_invalid`、`narrative_invalid` 分别计数记录至遥测事件；格式修复绝不编造字段值或伪造引用，未通过校验保持既有安全降级路径。

---

## 5. FinScope 硬性红线核对
- [ ] **数据源可溯源**：裁剪输入不丢失来源编号、报告期与时间边界；冲突证据完整保留
- [ ] **缺失即“未覆盖”**：缺失数据仍明确标注“未覆盖”，摘要不得淡化硬风险
- [ ] **读写边界**：GET 严格只读（含 SSE 订阅与快照），不触发 Provider/LLM/刷新；空闲预取不触发 POST
- [ ] **计算与安全**：确定性评分与硬风险结果与基线逐项一致；不改写历史简报、不跨租户、不重复扣退额度；日志与 SSE 绝不泄露密钥、Token、账号邮箱、提示词或原始正文

---

## 6. 验收命令（Windows PowerShell 5.1，禁止 `&&`）
```powershell
.venv\Scripts\python -m pytest --basetemp="$env:TEMP\finscope-pytest" -q
Set-Location web
npm run typecheck
npm test -- --run
npm run lint
npm run build
Set-Location ..
docker compose config --no-interpolate --quiet
docker compose -f docker-compose.prod.yml config --no-interpolate --quiet
git diff --check
```

---

## 7. 实施与验收记录（按批次据实填写）

### R1 交付与验收
- 状态：已完成离线验收（待跨端二级 Code Review）
- **R1 后端（Codex）**：
  - 新增 `src/finscope/services/research_telemetry.py`（logger `finscope.research.telemetry`，严格脱敏与白名单约束，单调时钟分离分支与阶段墙钟耗时，缺失 `usage` 记为 `null`，故障隔离）。
  - 埋点接入 `src/finscope/workers/tasks.py`、`src/finscope/api/routers/actions.py`、`src/finscope/services/actions.py`、`src/finscope/graph/live.py`、`src/finscope/agents/llm_nodes.py`。
  - SSE 后端 `src/finscope/api/routers/research.py` 已捕获 Redis `pubsub.get_message` 运行期异常并自动安全关闭降级 DB 轮询兜底，保持终态单调即刻退出。
  - 验证结果：新增 `tests/api/test_research_stream_telemetry.py`（14 项）与定向 33 项、全量 `708 passed`，`git diff --check` 退出 0。
- **R1 前端（Antigravity）**：
  - 新增 `web/src/api/researchStream.ts`（`fetch` + `ReadableStream` + `TextDecoder({ stream: true })`，Bearer Header 鉴权、复用 401 单次刷新、403/404 即停、空闲流超时检测）与 `web/src/hooks/useResearchJobStream.ts`（SSE 正常期间 0 轮询、断流先拉快照再 `1s/2s/4s` 重连、3 次失败降级 2.5s 轮询、刷新恢复在途任务、换号/退出中止与终态单调防护）。
  - 接入 `web/src/features/research/WorkbenchPage.tsx`（实时阶段、累计已用秒数、连接模式与可自由离开提示；终态失败保持 Toast 提醒不渲染错误横幅）。
  - 验证结果：新增 `researchStream.test.ts`（5 项）与 `useResearchJobStream.test.tsx`（6 项，含 20 次模拟任务 0 轮询验证）+ `workbenchArchive.test.tsx` 集成回归。

### R2 交付与验收
- 状态：已完成离线验收与拆包构建（待跨端二级 Code Review）
- **改动**：
  - `web/src/App.tsx` 全 8 路由改为 `React.lazy` + `Suspense` + `RouteChunkErrorBoundary`（`sessionStorage` 防无限刷新循环，60s 窗口至多自动恢复一次，保留 URL）。
  - `web/src/features/research/ArchivePage.tsx` 将 `htmlReport.ts`（`41.72 KB` raw / `12.13 KB` gzip）与 `BriefReportPreviewModal`（`2.24 KB` raw / `1.16 KB` gzip）改为按需动态加载。
  - `web/src/utils/prefetch.ts` + `LoginPage.tsx` + `PrimaryNav.tsx` 实现弱网/省流量（`saveData` / `2g` / `slow-2g`）保护下的静态 chunk 空闲与悬停预取（零 API 请求）。
  - `web/vite.config.ts` 仅做 `vendor-react` 最小化拆包调优（不引入新依赖、不改锁文件）。
- **拆包前后对比（`web/dist/assets/` 实测）**：
  - 基线（`60cf28f`）：单一主入口 `index-gprlX9bw.js` `1,480.2 KB` raw（`~468 KB` gzip / 线上 `487 KB` compressed）；总 JS `1,653.4 KB` raw。
  - 优化后：
    - 入口壳（`index` + `vendor-react`）：`356.4 KB` raw / **`121.9 KB` gzip**（**-74%**）
    - `/login` 首屏必需 JS 全闭包：`555.8 KB` raw / **`190.3 KB` gzip**（**-59%，达成 ≤ 200 KB 目标**）
    - `/candidates` 首屏全闭包：`1,077.9 KB` raw / `360.6 KB` gzip（**-23%**）
    - `/workbench` 首屏全闭包：`1,024.8 KB` raw / `347.0 KB` gzip（**-26%**，且排除 `lightweight-charts` `55.9 KB` gzip 与 `Table` `58.3 KB` gzip）
    - `/briefs` 初始打开排除 `htmlReport`（`12.1 KB` gzip）与预览弹窗（`1.2 KB` gzip）
    - 全部 35 个 JS chunk 总原始体积 `1,643.4 KB`（较基线还减少 `10 KB`，无碎片化膨胀）。
  - 验证结果：新增 `RouteChunkErrorBoundary.test.tsx`（3 项）与 `prefetch.test.ts`（2 项），`npm run typecheck`、`npm run lint`、`npm run build` 全零告警通过。

### R3 交付与验收
- 状态：已完成离线验收（待跨端二级 Code Review）
- **改动（Codex）**：
  - `src/finscope/agents/llm_nodes.py`：实现分角色输入裁剪（存在聚合技术包且逐日行情 > 6 条时保留聚合包 + 首尾锚点/近 5 日 + 已引用条，同源完全重复新闻/公告合并并保留冲突/不同日期/不同类型证据，反驳轮聚焦争议与已引用证据，精简主编 `event` 载荷并使用紧凑 JSON 序列化，完整保留所有 `S`/`C` 别名与 `scorecard_boundary`）。
  - `src/finscope/services/actions.py`：`_enrich_stock_before_research` 改为 18s 共享单调截止时间 + SQLite 写库截止门控（`_deadline_repository`），阻止超时后迟到后台线程污染本次冻结快照，准确记录 `timed_out=True`。
  - `tests/test_r3_agent_speedup_replay.py`（新增）：65 日线 + 财报 + 估值 + 重复/冲突新闻 + 2 轮完整辩论离线对照测试、共享截止时间与迟到线程隔离测试、8 类分类校验/重试遥测回归测试。
- **离线实测对照数据**：
  - 2 轮 8 次模型调用总输入字符：`121,008` → **`57,711`**（**减少 `52.31%`**）
  - 估算输入 Token（UTF-8 字节 / 3）：`49,622` → **`23,541`**（**减少 `52.56%`**）
  - 确定性评分、硬风险标志、覆盖率、未覆盖标注、冲突新闻保留、结构化校验通过率与有效引用率 100% 零退化（注：离线估算不代表线上真实模型延迟）。
  - 验证结果：定向 `66 passed`、全量 `720 passed`，`git diff --check` 退出 0。

### 跨端二级 Code Review（Codex 只读评审）
- **首轮复核（`task_d9e56be2a9f8`）**：发现 4 项 Blocker 与 3 项 Suggestion：
  1. `web/src/api/client.ts` / `authStore.ts` 旧 401 刷新可能覆盖或清空换号/退出后的新会话 → 已引入单调 `sessionGeneration` 与 `applyRefreshedSession` 隔离并补 2 项回归。
  2. `web/src/api/client.ts` 非 JSON 的 403/404 丢失 `status` 导致快照重试不停止 → 已引入 `parseJsonSafely` 保留 `response.status` 并补回归。
  3. `web/src/app/RouteChunkErrorBoundary.tsx` 在 `sessionStorage` 不可用时仍刷新导致循环 → 已改为写后读回校验，失败直接展示手动恢复 UI 并补回归。
  4. `src/finscope/services/actions.py` 截止时间检查与提交非原子且部分提交后超时跳过重算 → 已引入共锁 `_EnrichmentCommitFence`、合并 `fence.committed_any` 触发重算，并限制每进程 16 个守护线程名额（60s 阻塞任务 1.26s 正常退出）。
  5. `src/finscope/api/routers/research.py` SSE Redis 消息改为纯唤醒信号，统一按 `user_id` 回读数据库输出 DTO。
  6. `web/src/hooks/useResearchJobStream.ts` 过滤旧终态并修复新任务首帧 `isActive` 状态。
- **二轮复核（`task_17016957ab2b`）**：
  - 确认首轮 7 项中的非 JSON 状态、存储写后读回、首帧状态、Redis 按用户回读、有界守护线程与提交共锁均已落实。
  - **按负责人裁决已完成全部 2 项残余边界 + 1 项建议补修**：
    - **认证 Cookie 与并发刷新闭环**：前端 [client.ts](file:///D:/Antigravity工程/mini项目/web/src/api/client.ts) 与 [auth.ts](file:///D:/Antigravity工程/mini项目/web/src/api/auth.ts) 串行化认证状态切换并在登录/注册/登出前中止并排空在途 `/auth/refresh`；同会话代次并发 401 自动复用已轮换新 Token 重试一次；后端 [sqlite.py](file:///D:/Antigravity工程/mini项目/src/finscope/storage/sqlite.py) 与 [auth.py](file:///D:/Antigravity工程/mini项目/src/finscope/services/auth.py) 通过原子 `WHERE session_id = ? AND revoked_at IS NULL` 防止并发登出/刷新重放并签发迟到 Cookie。
    - **补全重算失败显式中止**：[actions.py](file:///D:/Antigravity工程/mini项目/src/finscope/services/actions.py) 中 `_recalculate_refreshed_scorecard` 失败不再静默吞错，显式返回 `scorecard_recalculation_failed` 中止本次简报并按失败路径自动退还额度；选股榜同步 `_sync_single_screener_row` 保持独立隔离；前端 [researchErrorPresentation.ts](file:///D:/Antigravity工程/mini项目/web/src/features/research/researchErrorPresentation.ts) 补充对应中文提示。
- **全量回归门禁实测**：
  - 后端全量 `pytest --basetemp="$env:TEMP\finscope-pytest" -q`：**`728 passed`**（基线 `694 passed`，新增 `34` 项自动化测试；无新增外部依赖与数据库迁移）。
  - 前端全量：`npm run typecheck` 退出 0、`npm test -- --run` **`42/42` 文件 `185 passed`**、`npm run lint`（`--max-warnings=0`）退出 0、`npm run build` 退出 0。
  - `docker compose config --no-interpolate --quiet`：退出 0；`docker compose -f docker-compose.prod.yml config --no-interpolate --quiet`：退出 0；`git diff --check`：退出 0；`docs/day8_test_evaluation_report.md` 保持与 `HEAD` 一致。
