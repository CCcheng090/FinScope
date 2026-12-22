# Spec: 读者优先的交互式 HTML 研究简报 v2（提示词重构 + 可选附录导出 + 放弃 PDF）

## 1. 目标与非目标
- **目标**：
  1. **全面转向读者优先的高总结性研报体验**：参考极简高信息密度研报范式（结论先行、一句定调、数字清晰、情景推演、零官僚防御腔），让线上用户 2–3 分钟内即可读懂单只股票的核心局势、核心看点、主要风险与后续观察信号。
  2. **重构后端最终输出 Agent（`research_manager`）提示词与结构化输出**：在 `ResearchBrief` 上新增向后兼容的可选字段 `executive_brief: ExecutiveBrief | None = None`，重构 `research_manager` 的 System Prompt 与 3 套内置策略包描述，去除正文来回重复的防御性/审计官僚套话（免责声明仅在报告最底部保留一句），同时强化 `executive_brief` 与 `debate_verdict` 独立容错，降低长输出截断导致整体失败的概率。
  3. **放弃 PDF，专注单文件交互式 HTML 研报**：移除 PDF 导出链路，充分发挥 HTML 独有优势（顶部 Tab 切换、明暗阅读模式切换、情景推演卡片、可勾选观察清单、量化进度条与指标投票可视化、证据检索与锚点高亮）。
  4. **主次分离与选择性导出**：默认预览/导出的 HTML 仅呈现精炼总结主报告；提供两个显式开关（默认关闭）由用户自主决定是否附带「多空辩论与分析师过程」与「可溯源证据附录」。站内归档简报页同步做主次分层 Tab，避免一打开就被大段辩论和证据刷屏。
- **不做（明确边界）**：
  - 不新增/删除外部依赖或修改锁文件（`requirements.txt`、`pyproject.toml`、`web/package.json`、`web/package-lock.json` 保持不变；`jspdf` 是否清理留待用户后续确认）。
  - 不修改数据库表结构，不新增 Alembic 迁移（`ResearchBrief` 整体通过 JSON 序列化落库，新增默认 `None` 字段天然零迁移向后兼容）。
  - 不放宽「禁止买卖建议/目标价/涨跌预测」及「确定性评分不可改写」的合规与安全红线。
  - 不触发任何 GET 写操作、外部 Provider 刷新或 LLM 自动调用。

## 2. 涉及目录与分工边界
- **Phase 1 — Codex 负责（后端核心与测试）**：
  - 允许修改：
    - `src/finscope/models.py`
    - `src/finscope/agents/llm_nodes.py`
    - `src/finscope/agents/nodes.py`
    - `src/finscope/agents/presets/institutional_balanced.json`
    - `src/finscope/agents/presets/momentum_catalyst.json`
    - `src/finscope/agents/presets/strict_risk_defense.json`
    - `src/finscope/graph/state.py`
    - `src/finscope/graph/live.py`（仅在 `LiveWorkflowState` 新增 `ExecutiveBrief` 导入及可选字段 `executive_brief: NotRequired[ExecutiveBrief | None]`）
    - `src/finscope/services/read_models.py`
    - `tests/`（相关模型、Agent 节点、API 契约测试）
  - 禁止修改：`web/**`、`alembic/**`、`requirements.txt`、`pyproject.toml`、`docs/specs/**`（实施记录由验收时补充）。
- **Phase 2 — Antigravity 负责（前端 UI、交互式 HTML 研报与验收）**：
  - 允许修改：
    - `web/src/types/api.ts`
    - `web/src/features/research/briefReportModel.ts`
    - `web/src/features/research/htmlReport.ts`
    - `web/src/features/research/BriefReportPreviewModal.tsx`
    - `web/src/features/research/ArchivePage.tsx`
    - `web/src/features/research/pdfExport.ts`（删除）
    - `web/src/features/research/pdfExport.test.ts`（删除）
    - `web/src/features/research/briefReport.test.ts`、`ArchivePage.test.tsx`、`workbenchArchive.test.tsx`
    - `web/src/styles/globals.css`
  - 禁止修改：`src/finscope/**`、`web/package.json`、`web/package-lock.json`。
- **并发写隔离约束**：遵循 `AGENTS.md`，同一 Worktree 内同一时刻仅允许一个 Agent 写代码。先由 Codex 完成 Phase 1 后端实现与自测，再由 Antigravity 验收后进入 Phase 2 前端实现，最后交 Codex 执行合并前二级 Code Review。

## 3. 接口 / 数据契约（写死细节，不留模糊项）

### 3.1 后端领域模型（`src/finscope/models.py`）
新增以下两个模型：

```python
class BriefScenario(BaseModel):
    """Conditional forward-looking research scenario without trade prescriptions."""

    model_config = ConfigDict(str_strip_whitespace=True)

    label: str = Field(min_length=1, max_length=60)
    condition: str = Field(min_length=1, max_length=240)
    implication: str = Field(min_length=1, max_length=240)
    watch_metric: str = Field(min_length=1, max_length=160)


class ExecutiveBrief(BaseModel):
    """Reader-first synthesized research report sections."""

    model_config = ConfigDict(str_strip_whitespace=True)

    headline: str = Field(min_length=1, max_length=120)
    verdict_tag: str = Field(min_length=1, max_length=40)
    core_thesis: str = Field(min_length=1, max_length=1500)
    key_drivers: list[str] = Field(default_factory=list, max_length=5)
    key_risks: list[str] = Field(default_factory=list, max_length=5)
    scenarios: list[BriefScenario] = Field(default_factory=list, max_length=3)
    watch_checklist: list[str] = Field(default_factory=list, max_length=5)
    coverage_note: str | None = Field(default=None, max_length=300)
```

在 `ResearchBrief` 中新增可选字段（保持旧数据 100% 向后兼容）：
- `executive_brief: ExecutiveBrief | None = None`
- `disclaimer: str = "本简报仅供研究参考，不构成任何投资建议或交易指引。"`（保留历史存档中的原值）

### 3.2 API 透传契约（`GET /api/v1/research-runs/{run_id}`）
- 路由保持不变、只读 `GET`。
- `src/finscope/services/read_models.py` 的 `archived_run_detail` 在返回 `brief` 字典中新增键：
  - `"executive_brief": exec_brief.model_dump(mode="json") if exec_brief is not None else None`
- 已有字段（`brief_id`、`event`、`assessments`、`final_summary`、`risk_level`、`evidence_completeness`、`action`、`generated_at`、`disclaimer`、`debate_verdict`）语义与结构完全不变。

### 3.3 `research_manager` 提示词与校验契约（`src/finscope/agents/llm_nodes.py` + `presets/*.json`）
- **输出 Schema `_SynthesisPayload`**：
  - 在原有字段（`final_summary`、`key_facts`、`disagreement`、`data_gaps`、`confidence`、`debate_verdict`）基础上新增可选字段 `executive_brief: _ExecutiveBriefPayload | None = None`。
  - `_KNOWN_SYNTHESIS_FIELDS` 加入 `"executive_brief"`；严禁确定性键（`score`/`rating`/`hard_risk` 等）混入 `executive_brief` 或 `scenarios`。
  - 在 `_normalize_synthesis_payload` 中对 `executive_brief` 做温和容错标准化（长度柔和截断、字符串/列表兼容、去除无害元数据键）。
- **提示词文风要求**：
  - 定位为「FinScope 首席研究主编与综合裁决官」，面向终端投资者撰写**结论先行、流畅克制、高信息密度**的研究简报。
  - **明确禁止在正文（`headline`/`core_thesis`/`key_drivers`/`key_risks`/`scenarios`/`watch_checklist`/`final_summary`）中反复输出防御性/审计官僚套话**（如“不构成投资建议”“未搜到利空不能视为安全”“不代表无风险”“仅代表生成时核查范围”“不能证明结构性反转”等）；免责声明由系统统一在页尾展示。
  - 缺失信息只在 `coverage_note` 和 `data_gaps` 中客观、简明列出（如“暂缺 PE(TTM) 与部分公告正文”），绝不虚构或美化缺失数据。
  - `scenarios` 仅陈述客观演化条件、逻辑影响与跟踪指标，严禁出现买卖建议、仓位建议、目标价或涨跌预测。
  - 长度预算精炼：`headline` 15–40 字，`verdict_tag` 4–12 字，`core_thesis` 250–500 字，`key_drivers` 2–4 条，`key_risks` 2–4 条，`scenarios` 2–3 条，`watch_checklist` 2–4 条，`final_summary` 简洁凝练（可与 `core_thesis` 一致或精炼概括，不超过 600 字），避免触发 `token_truncated`。
- **校验与独立容错**：
  - `executive_brief` 的所有文本字段必须纳入 `_validate_output_narrative`，确保禁止交易指令与禁止篡改冻结评分卡边界的防线 100% 生效。
  - 二轮修复（`repair_attempt > 0`）容错解耦：
    - 若仅 `debate_verdict` 校验失败而 `final_summary`（及可选 `executive_brief`）合法，降级 `debate_verdict=None` 并保留 `executive_brief` 与 `final_summary`；
    - 若仅 `executive_brief` 校验失败而 `final_summary` 合法，降级 `executive_brief=None` 并保留 `final_summary`（绝不因局部摘要排版字段失败导致整个综合结论报废为“证据不足，建议人工复核”）。
  - 注意保持现有 `make_llm_synthesis_node`、`request_llm_synthesis`、`request_llm_synthesis_with_verdict` 的返回兼容（可新增 `request_llm_synthesis_full` 或由 `make_llm_synthesis_node` 内部更新 `state["executive_brief"]`，确保已有调用方和现有测试不因返回值解包数量变化而报错！）。
- **内置策略包（`src/finscope/agents/presets/*.json`）**：
  - 更新 3 套内置包中 `roles.research_manager` 的 `methodology` / `checklist` / `debate_stance_rules`，保留各自策略风格（均衡/动量/价值防御），移除促使模型反复输出防御腔与长篇排除八股文的措辞，明确指向高总结性读者研报输出。

### 3.4 前端与交互式 HTML 研报契约（`web/`）
- **导出选项类型**：
  ```ts
  export interface HtmlReportOptions {
    includeDebate?: boolean   // 默认 false：是否附带多空对抗与三大分析师过程
    includeSources?: boolean  // 默认 false：是否附带可溯源证据附录
    embeddedPreview?: boolean // 站内弹窗预览模式
  }
  ```
- **移除 PDF**：删除 `pdfExport.ts` 与 `pdfExport.test.ts`，工具栏与预览弹窗仅保留 HTML 研报预览与导出。
- **默认精简 HTML 主报告结构**：
  - 顶部深墨报头：股票名 + 代码 + `verdict_tag` + 大号 `headline` + 紧凑核心数字带（确定性评分、综合评级、数据覆盖率、风险状态、生成时间与模型）+ 交互工具条（阅读视图 Tab + 明暗切换开关）。
  - 主报告内容（默认直接呈现）：
    1. 核心研判（`core_thesis`）
    2. 核心看点 vs 主要风险（双栏对照，直击要害，零防御官腔）
    3. 情景推演与跟踪清单（2–3 张情景卡片 + 可勾选跟踪清单）
    4. 量化画像（确定性因子分项得分条 + 权重/贡献 + TV 技术投票分布 + 极简数据覆盖备注）
  - 附加交互 Tab（仅在用户勾选导出时包含）：
    - `includeDebate: true` → 增加「多空交锋与分析师」交互 Tab（按轮次/角色筛选、手风琴展开）
    - `includeSources: true` → 增加「溯源证据库」交互 Tab（按类型筛选、搜索过滤、正文引用角标点击跳转高亮）
  - 页尾 `<footer>`：仅保留一句简洁免责声明 + 简短归档元信息。
- **安全边界（零 XSS）**：
  - 所有动态文本 100% 经过 `escapeHtml` 转义，外链严格限制 `http:` / `https:`；
  - 独立 HTML 中的交互逻辑（Tab 切换、主题切换、证据搜索、清单勾选）使用**纯静态固定脚本**操作已转义的 DOM 属性（`data-*`），严禁将任何动态数据直接插值到 `<script>` 中；站内预览弹窗支持隔离交互而不污染宿主页面。
- **旧简报降级**：当 `brief.executive_brief` 为空时，前端从 `final_summary`、`debate_verdict`、各分析师摘要与 `scorecard` 自动提炼总结视图，并柔化冗余的系统防御提示。

## 4. FinScope 硬性红线核对
- [x] **数据源可溯源**：底层 `claim_evidence`、`evidence_ids` 与冻结快照完整保留；用户可随时勾选导出「可溯源证据附录」。
- [x] **缺失即“未覆盖”**：缺失因子与数据缺口如实显示「未覆盖」及客观覆盖备注，不伪造分数、不宣称无风险；仅去除明面反复刷屏的防御性说教措辞。
- [x] **读写边界**：HTML 预览与导出完全基于已归档只读 DTO，不触发外部 Provider 或 LLM；不新增写接口。
- [x] **计算与安全**：确定性评分与风控边界不可被 LLM 改写；交易指令拦截正则覆盖全部新增 `executive_brief` 字段；HTML 渲染防 XSS；页尾固定一句免责声明。

## 5. 验收标准（Windows PowerShell 5.1，禁止 `&&`）
- [x] **Phase 1 后端验收（Codex 执行，Antigravity 复核）**：
  - `.venv\Scripts\python -m pytest --basetemp="$env:TEMP\finscope-pytest" -q` 全量 676 通过，定向 45/50 通过；
  - 新增/更新单测覆盖：`ExecutiveBrief` / `BriefScenario` 校验与旧 JSON 反序列化兼容、`research_manager` 新提示词输出解析、交易指令拦截、局部字段失败降级不报废整体结论、`GET /api/v1/research-runs/{run_id}` 透传 `executive_brief`。
- [x] **Phase 2 前端验收（Antigravity 执行）**：
  - `Set-Location web; npm run typecheck; npm test -- --run; npm run lint; npm run build` 全部通过（38 个测试文件 / 154 条用例通过，`eslint --max-warnings=0` 零警告，`tsc -b && vite build` 成功）；
  - 验证 PDF 导出已彻底移除；默认导出的精简 HTML（~31KB）不含多空长篇辩论与证据表且仅在页尾保留一句免责声明；勾选开关后正确附带交互式辩论/证据 Tab；XSS 与旧归档降级测试通过。
- [x] **Phase 3 浏览器实测 & Codex 二级 Code Review**：
  - [x] 浏览器实测完成：精简版全页渲染 + 完整版深色主题切换、清单勾选、Tab 切换、证据关键词搜索全部正常且控制台零错误；
  - [x] Codex 二轮独立二级 Code Review 通过（`Blocker: 无`；首轮 1 项 Blocker + 4 项 Suggestion 与二轮 1 项 Unicode 码点计数 Suggestion 均已闭环修复）。

## 6. 实施与交接记录
- Phase 1（Codex 后端）：已完成（修改 `src/finscope/models.py`、`src/finscope/agents/llm_nodes.py`、`src/finscope/agents/nodes.py`、`src/finscope/agents/presets/*.json`、`src/finscope/graph/state.py`、`src/finscope/graph/live.py`、`src/finscope/services/read_models.py` 及 3 个测试文件；全量 676 条 pytest 通过）。
- Phase 2（Antigravity 前端）：已完成（修改 `web/src/types/api.ts`、`web/src/api/parsers.ts`、`web/src/features/research/briefReportModel.ts`、`web/src/features/research/htmlReport.ts`、`web/src/features/research/BriefReportPreviewModal.tsx`、`web/src/features/research/ArchivePage.tsx`、`web/src/styles/globals.css` 及 3 个测试文件；删除 `web/src/features/research/pdfExport.ts` 与 `pdfExport.test.ts`；全量前端测试、lint 与生产构建通过）。
- Phase 3（联调与二级 Review）：Codex 二轮只读复核确认 `Blocker: 无`，已顺手吸收全部 Suggestion（含 `parsers.ts` Unicode 码点计数对齐 Pydantic）。待用户确认提交与重新部署。
