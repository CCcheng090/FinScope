# Spec: 空方引用校验修复与多空辩论完整性执行规范（P0 → 前端保护 → P1）

> 依据：[2026-12-23-bear-citation-and-debate-integrity.md](file:///D:/Antigravity工程/mini项目/docs/specs/2026-12-23-bear-citation-and-debate-integrity.md)（分析基准 `f3cef9e`）
> 核心约束：零 DB 表迁移、零新增依赖、不修改确定性评分/硬风险公式、不改额度计费、不回写历史归档 JSON、GET 零外部模型调用、严格单 Worktree 单写者。

---

## 1. 跨端共享契约（全部可选向后兼容）

### 1.1 `AgentAssessment`（`src/finscope/models.py` & `web/src/types/api.ts`）
保留既有字段不变，新增 2 个服务端赋值的可选字段（禁止从模型 JSON 采信；历史归档缺失时为 `None`/`undefined`，绝不自动视作 `ok`）：
- `outcome: Literal["ok", "abstained", "no_upstream", "invalid_output"] | None = None`
  - `ok`：包含 ≥ 1 条通过全部校验的有效观点。
  - `abstained`：存在可用上游输入，返回 `findings=[]` 且在 `data_gaps`/`uncertainties` 中给出非空客观说明。
  - `no_upstream`：服务端确认无可用上游（首轮无领域观点，或反驳轮无对手前序观点）。
  - `invalid_output`：最多 2 次尝试（首次 + 1 次受限修订）后仍未通过校验而降级。
- `validation_code: str | None = None`
  - 仅在最终失败（`outcome == "invalid_output"`）时写入白名单错误子类；首次失败后一次修订恢复的节点不写此字段（只记遥测）。

### 1.2 `DebateVerdict`（`src/finscope/models.py` & `web/src/types/api.ts`）
保留既有 `rounds_completed`、`stopped_reason: Literal["max_rounds", "converged", "insufficient_upstream"]`、`consensus_points`、`issues`、`key_watch_triggers` 不变，新增可选字段：
- `debate_complete: bool | None = None`：所有已执行轮次均有双方有效观点且满足合法停止条件时为 `True`；否则 `False`。
- `stop_detail: Literal["invalid_output", "missing_node", "no_upstream", "abstained", "conceded", "no_new_evidence", "max_rounds"] | None = None`
- `affected_roles: list[str] = Field(default_factory=list)`：如 `["bear_researcher"]` 或 `["bull_researcher", "bear_researcher"]`。
- `last_complete_round: int | None = Field(default=None, ge=0, le=5)`：从第 1 轮起最后一个连续双方均有效的轮次；首轮即缺席为 `0`。
- `restricted_issue_count: int | None = Field(default=None, ge=0)`：被确定性后检/终审降级为 `insufficient_evidence` 的议题数。

### 1.3 `WorkbenchRecentBrief`（`src/finscope/services/read_models.py` & `web/src/types/api.ts`）
`workbench.recent_briefs` 不得绕过辩论完整性保护直接从单边议题算出 `bull`/`bear`/`draw`：
- 统一经只读纯函数评估辩论完整性（兼容新字段与旧归档）；未完成时 `verdict_winner` 强制返回 `"insufficient_evidence"`，并在 `final_summary` 使用安全完整性提示。
- 新增可选字段：`debate_complete: bool | None`、`debate_integrity_note: str | None`。

### 1.4 遥测白名单（`src/finscope/services/research_telemetry.py`）
- 保留既有 `error_category` 兼容大类，新增细分白名单字段：
  - `llm_validation_outcome`：增加 `debate_round`、`debate_stage`、`validation_code`、`item_index`、`required_count`、`missing_count`、`exhausted`、`outcome`。
  - `debate_moderator_decision`：增加 `bull_valid_count`、`bear_valid_count`、`stop_detail`、`affected_roles`、`debate_complete`、`last_complete_round`。
  - 新增 `debate_adjudication_audited`：`debate_complete`、`restricted_issue_count`、`stop_detail`。
- 错误子类白名单：`unknown_claim_alias`、`missing_domain_claim`、`missing_required_source`、`unknown_source_alias`、`source_not_visible`、`opening_target_forbidden`、`wrong_target_role`、`wrong_target_round`、`empty_without_gap`、`invalid_relation`、`projection_incomplete`、`token_truncated`、`json_invalid`、`schema_invalid`、`narrative_invalid`、`structured_contract_invalid`。
- 严禁记录原始提示词、模型返回文本、错误引用原文、来源正文、密钥、邮箱或原始异常字符串。

---

## 2. 分批执行与分工

### Phase 1（Codex）：后端 P0（批次 A + 批次 C）
- 文件边界：`src/finscope/models.py`、`src/finscope/graph/state.py`、`src/finscope/graph/live.py`、`src/finscope/graph/validation.py`、`src/finscope/agents/nodes.py`、`src/finscope/agents/llm_nodes.py`、`src/finscope/services/research_telemetry.py`、`src/finscope/services/read_models.py`、`tests/test_adversarial_debate_graph.py`、`tests/test_llm_nodes.py`、`tests/test_r3_agent_speedup_replay.py`、`tests/api/test_research_stream_telemetry.py`、`tests/api/test_research.py`。
- 核心验收：
  1. 主持节点严格按 6 级优先级执行，单边缺席/失败/弃答/无上游绝不判 `converged` 且不被 `max_rounds`（含上限 1）覆盖。
  2. Manager 生成前获知辩论完整性与可裁决范围；生成后及入库终审使用同一纯函数强校验：凡 `bull_stronger`/`bear_stronger`/`balanced` 必须满足辩论完整 + 该议题双方引用均非空且全部合法；违规降级为 `insufficient_evidence`、清理非法 ID 并替换带方向文案；全局未完成时清空 `consensus_points` 并用安全模板替换比较性执行摘要/总结（区分校验失败与主动弃答）。
  3. 历史反序列化 `ResearchBrief.model_validate_json` 不受新规则阻断；`read_models.py` 的 `recent_briefs` 同步受保护；`evidence_completeness` 原覆盖率定义保持不变。
  4. 固定第 4 节 9 例离线回归 + 完整主持矩阵 + 裁决/终审/读模型绕过测试 + 遥测子类脱敏测试。

### Phase 2（Antigravity）：前端只读保护（批次 B）
- 文件边界：`web/src/types/api.ts`、`web/src/api/parsers.ts`、`web/src/features/research/debateIntegrity.ts`（新增）、`web/src/features/research/briefReportModel.ts`、`web/src/components/research/DebateTheater.tsx`、`web/src/features/research/ArchivePage.tsx`、`web/src/features/research/htmlReport.ts`、`web/src/features/research/WorkbenchPage.tsx`、`web/src/styles/globals.css` 及对应单测。
- 核心验收：
  1. 单一纯函数 `evaluateDebateIntegrity` 覆盖新归档、旧版分轮归档与旧版非辩论归档；只读不改冻结 JSON。
  2. 详情页、工作台历史列表、辩论剧场、研报预览、HTML 导出与打印视图全部复用同一保护逻辑：缺方取消绿色收敛标签、隐藏胜负/均衡/共识，独立展示「已保存结论的证据覆盖率」与「多空辩论完整性」，不把正常 2 轮收敛样本误判为异常。

### Phase 3（Codex）：后端 P1 输入统一与精准修订（批次 D）
- 文件边界：`src/finscope/agents/llm_nodes.py`、`src/finscope/services/research_telemetry.py`（如需）、`tests/test_llm_nodes.py`、`tests/test_adversarial_debate_graph.py`、`tests/test_r3_agent_speedup_replay.py`。
- 核心验收：
  1. 单次调用及其修订共用同一只读引用映射；`allowed_source_ids` 与可见可还原来源严格一致（投影前先保护全部允许领域观点的必需来源；仍缺失时排除该观点并记 `projection_incomplete`，不放宽校验）。
  2. 分离校验 `allowed_domain_claim_ids` 与 `allowed_target_claim_ids`（首轮 `target_claim_ids` 必须为空，禁止借目标字段满足上游要求；禁止静默将非法 `relation` 改写为 `rebut`）。
  3. 按阶段生成合法动态示例，删除互相冲突的通用空上游示例；单节点仍严格最多 2 次尝试（首次 + 1 次按错误子类与条目序号精准反馈的修订，禁止服务端静默补齐引用）。
  4. 新增属性测试（凡允许引用的领域观点其必需来源均可从可见集合还原）及各阶段示例自检测试。

### Phase 4（Codex 独立只读 Review + 全量回归门禁）
- 独立只读 Codex 二级评审（Blocker / Suggestion），清零 Blocker 后运行全量 Python `pytest`、前端 `typecheck`/`test`/`lint`/`build`、`docker compose config`（dev & prod）与 `git diff --check`。

---

## 3. 实施与验收记录（按阶段据实回填）

- Phase 1（后端 P0）：已完成离线验收（Codex 交付 15 个文件，含授权补充 `src/finscope/api/schemas/stocks.py` `WorkbenchRecentBriefDTO` 可选字段及两处旧测试夹具修正；定向 180+/187 项、全量 `837 passed`，`git diff --check` 退出 0，`docs/day8_test_evaluation_report.md` 哈希不变）。
- Phase 2（前端保护）：已完成离线验收（Antigravity 交付 `debateIntegrity.ts` 共享纯函数，接入 `types/api.ts`、`parsers.ts`、`briefReportModel.ts`、`DebateTheater.tsx`、`ArchivePage.tsx`、`htmlReport.ts`、`WorkbenchPage.tsx` 及 `debateIntegrity.test.tsx`/`workbenchArchive.test.tsx`；`npm run typecheck`、`npm run lint`、`npm run build` 均退出 0，前端 43 个测试文件共 191 项单测全部通过）。
- Phase 3（后端 P1）：已完成离线验收（Codex 交付 4 个文件：`src/finscope/agents/llm_nodes.py`、`tests/test_llm_nodes.py`、`tests/test_adversarial_debate_graph.py`、`tests/test_r3_agent_speedup_replay.py`；实现单次调用冻结引用映射、压缩前必需来源保护与缺失恢复/排除、可见即允许 `allowed_source_ids`、原始字段分离校验、按阶段动态合法示例及唯一一次按子类与条目序号精准修订；定向 215 passed、Codex 全量 883 passed，两轮 R3 字符 `121396 -> 55665` 节省 `54.15%`、估算 Token `49722 -> 22830` 节省 `54.09%`、投影缺口为 `0`，`git diff --check` 退出 0）。
- Phase 4（只读评审与全量验收）：已完成并全部通过。
  - 首轮独立只读 Codex Review 检出 6 项 Blocker 与 2 项 Suggestion（主编比较性 `uncertainties` 清理、受限议题方向性 `topic`/`resolution_condition` 中性化、两处读模型传入冻结快照 `sources`、前端逐轮检查至 `roundsExecuted` 与全员合法引用校验、工作台缺 `note` 不回退原方向摘要、后端旧档无辩手保留“无法确认”语义、`parsers.ts` 严格校验 `issues` 条目结构），全部跨端修复并补齐回归测试。
  - 第二轮独立只读 Codex Review 放行（**Blocker 0**），剩余 1 项前端已保护无辩手旧档对齐 `unknown` 状态的非阻断建议亦已顺手补齐并补测。
  - 全量门禁实测：后端定向 **204 passed**（`4.15s`）、全量 **890 passed**（`148.21s`）；前端 `npm run typecheck`、`npm test -- --run`（**43/43 文件、193/193 项通过**）、`npm run lint`（`--max-warnings=0`）、`npm run build` 均退出 `0`；dev 与 prod `docker compose config --no-interpolate --quiet`、`git diff --check` 均退出 `0`，`docs/day8_test_evaluation_report.md` 哈希不变。
