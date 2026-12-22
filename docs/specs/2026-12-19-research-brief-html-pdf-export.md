# Spec: 研究简报出版级 HTML / 矢量 PDF 导出与站内研报预览

## 1. 目标与非目标
- **目标**：
  1. 彻底替换原有易出现 `[object Object]`、满屏反斜杠转义、英文原始字段泄漏与 Canvas 糊图的简报导出链路。
  2. 基于冻结的 `ResearchRunDetail` DTO 建立统一的中文结构化研报视图模型（`BriefReportModel`），覆盖执行摘要、确定性评分拆解（分项进度条 + TV 26 项投票 + 风险扣分/硬风险熔断 + 数据缺口/未覆盖项）、裁判分议题裁决与 20 日盯盘清单、多空对抗辩论轮次对照、三大领域分析师结论与可溯源证据附录。
  3. 提供**自包含离线可读的浅色纸感 HTML 研报**作为主导出格式（零外部资源依赖、严格防 XSS、内置锚点索引与打印样式）。
  4. 将 PDF 导出升级为**同源 HTML + `@media print` 隐藏 iframe 矢量打印/另存 PDF**（文字可选可搜索、中文零乱码、A4 分页不截断卡片、零新增外部依赖）。
  5. 在站内归档简报页（保持深色 Obsidian Glass 风格）新增**「研报预览」弹窗**（隔离预览浅色纸感研报并支持一键导出 HTML / 打印 PDF），并按用户确认直接移除「导出 Markdown」按钮。
- **不做（明确边界）**：
  - 不修改后端 Python 代码、`src/finscope/models.py`、数据库结构或 `/api/v1` 接口契约。
  - 不新增或删除 `requirements.txt`、`pyproject.toml`、`web/package.json` 及锁文件依赖。
  - 不重构站内 `ResearchBrief` 的深色 Obsidian Glass 卡片布局。
  - 不触发任何实时行情请求、外部 Provider 刷新或 LLM 调用。

## 2. 涉及目录与文件边界
- **允许修改 / 新增**：
  - `docs/specs/2026-12-19-research-brief-html-pdf-export.md`
  - `web/src/features/research/briefReportModel.ts`（新增：统一研报视图模型与安全文件名工具）
  - `web/src/features/research/htmlReport.ts`（新增：自包含浅色纸感 HTML 研报渲染与下载）
  - `web/src/features/research/BriefReportPreviewModal.tsx`（新增：站内浅色研报预览弹窗）
  - `web/src/features/research/pdfExport.ts`（重写：基于同源 HTML 的隐藏 iframe 矢量 A4 打印/另存 PDF）
  - `web/src/features/research/ArchivePage.tsx`（更新工具栏按钮与预览弹窗接入，移除 Markdown 导出按钮）
  - `web/src/features/research/frozenMarkdown.ts`（移除废弃模块，统一走 HTML/PDF 模型）
  - `web/src/styles/globals.css`（补充研报预览弹窗与工具栏样式）
  - `web/src/features/research/briefReport.test.ts`（新增：视图模型、HTML 转义/XSS、评分拆解与无乱码测试）
  - `web/src/features/research/pdfExport.test.ts`（更新：隐藏 iframe 矢量打印与清理测试）
  - `web/src/features/research/ArchivePage.test.tsx`、`web/src/features/research/workbenchArchive.test.tsx`（更新工具栏与安全导出测试）
- **禁止修改**：
  - `src/finscope/**`、`alembic/**`、`tests/**`、`requirements.txt`、`pyproject.toml`、`web/package.json`、`web/package-lock.json`、Docker 配置。

## 3. 接口 / 数据契约（写死细节，不留模糊项）
- **消费接口**：复用现有只读接口 `GET /api/v1/research-runs/{run_id}` 返回的 `ResearchRunDetail`（定义见 `web/src/types/api.ts`），导出与预览过程零网络请求。
- **核心模块签名**：
  - `buildBriefReportModel(run: ResearchRunDetail): BriefReportModel`
    - 仅投影冻结 DTO 事实字段；严禁输出 `prompt_version`、原始 prompt 或内部思考链字段。
    - 完整覆盖 Agent 别名：`manager`/`llm_synthesizer`/`research_manager`、`bull`/`bull_researcher`、`bear`/`bear_researcher`、`technical`/`technical_analyst`、`fundamental`/`fundamental_analyst`、`news`/`news_event_analyst`/`event_analysis`。
    - 将 `snapshot.scorecard` 中的 `score`、`rating`、`base_score`、`risk_penalty`、`coverage_rate`、`style`/`policy_version`、`hard_risk_triggered`、`hard_risk_flags`、`factor_scores`、`factor_statuses`、`factor_details.technical`、`data_gaps`、`risk_not_covered` 全部规范化为结构化中文展示字段，严禁对对象直接 `String(value)`。
  - `safeReportFilename(run: Pick<ResearchRunDetail, 'ts_code' | 'run_id'>, extension: 'html' | 'pdf'): string`
    - 仅允许 `[A-Za-z0-9_-]` 拼接，格式 `finscope-<safe_code>-<safe_run_id>.<ext>`，杜绝 `..` 和路径分隔符。
  - `renderResearchHtmlDocument(run: ResearchRunDetail, options?: { embeddedPreview?: boolean }): string`
    - 输出标准 `<!doctype html>` 自包含 HTML5 文档（`<meta charset="utf-8">` + 内联 `<style>` + `@page`/`@media print` A4 分页规则）。
    - 所有外部/动态文本经 `escapeHtml` 转义；来源外链仅放行 `http:` / `https:` 协议；文档不含 `<script>` 标签（独立导出页的打印按钮仅使用静态 `onclick="window.print()"`，站内预览通过 `<iframe sandbox="allow-same-origin">` 禁用脚本执行）。
  - `downloadResearchHtml(run: ResearchRunDetail, environment?: HtmlDownloadEnvironment): void`
  - `downloadResearchPdf(run: ResearchRunDetail, environment?: PdfExportEnvironment): void`
    - 通过隐藏 `iframe` 加载同源研报 HTML 并在加载完成后调用 `contentWindow.print()`，打印结束或超时后清理临时 `iframe`；设置文档 `<title>` 为无后缀安全文件名便于浏览器默认 PDF 命名。
- **ArchivePage 工具栏契约**：
  - 按钮顺序：`返回历史简报`、`研报预览`、`打印 / 导出 PDF`、`导出 HTML 研报`（主按钮）；不再展示 `导出 Markdown`。

## 4. FinScope 硬性红线核对
- [x] **数据源可溯源**：保留全部来源 ID、标题、类型、发布时间、摘录及校验后的可信链接，并在正文论点处通过 `[S1]` 等编号挂接到底部证据附录。
- [x] **缺失即“未覆盖”**：旧简报 `snapshot === null`、空因子、`data_gaps`、`risk_not_covered`、`unresolved_source_ids` 均显式标明「未覆盖 / 归档资料不可用」，硬风险未触发明确标注「仅代表生成时核查范围」，不粉饰为无风险。
- [x] **读写边界**：HTML 导出、PDF 打印与研报预览全部基于已读取的冻结 `ResearchRunDetail` 本地渲染，不发任何额外 HTTP 请求，不触发外部 Provider 或 LLM。
- [x] **计算与安全**：确定性评分原样展示后端冻结结果不重算；所有公告/新闻/模型文本按不可信输入做全量 HTML 转义与链接协议白名单过滤；免责声明在执行摘要区与页尾常驻展示。

## 5. 验收标准（Windows PowerShell 5.1，禁止 `&&`）
- [x] 前端类型检查、单测、Lint、构建全部通过：
  `Set-Location web; npm run typecheck; npm test -- --run; npm run lint; npm run build`
- [x] 单测验证：
  - 含完整 `scorecard`（含 `factor_scores` / `factor_details` / `hard_risk_flags`）、多轮对抗辩论与证据快照时，HTML 输出无 `[object Object]`、无原始 `strong_bull` / `bull_researcher` 英文泄漏、无多余反斜杠；
  - 恶意输入（`<script>`、`javascript:` URL、`../../` 路径穿越）全部被安全转义或过滤，且不泄露 `prompt_version`；
  - 缺失快照（`snapshot: null`）与缺失来源（`unresolved_source_ids`）显式呈现“未覆盖 / 归档资料不可用”提示；
  - PDF 矢量打印通过隐藏 `iframe` 拉起 `print()`，不调用 `window.open`、不发 `fetch`、并在 `afterprint` 后清理节点；
  - `ArchivePage` 移除「导出 Markdown」按钮，正常展示「研报预览」「打印 / 导出 PDF」「导出 HTML 研报」，点击预览弹窗渲染隔离 HTML。
- [x] 浏览器可视化验收：在真实浏览器中打开导出的 HTML 研报和站内预览弹窗，检查中文排版、多空双栏、评分条、证据锚点跳转与打印样式效果。

## 6. 实施与交接记录（完成后由执行方填写）
- 修改文件：
  - 新增：`docs/specs/2026-12-19-research-brief-html-pdf-export.md`、`web/src/features/research/briefReportModel.ts`、`web/src/features/research/htmlReport.ts`、`web/src/features/research/BriefReportPreviewModal.tsx`、`web/src/features/research/briefReport.test.ts`
  - 修改：`web/src/features/research/pdfExport.ts`、`web/src/features/research/ArchivePage.tsx`、`web/src/styles/globals.css`、`web/src/features/research/pdfExport.test.ts`、`web/src/features/research/ArchivePage.test.tsx`、`web/src/features/research/workbenchArchive.test.tsx`
  - 移除：`web/src/features/research/frozenMarkdown.ts`
- 执行命令与真实结果：
  - `Set-Location web; npm run typecheck` -> 通过（0 errors）
  - `Set-Location web; npm run lint` -> 通过（`eslint . --max-warnings=0`，0 warnings）
  - `Set-Location web; npm run build` -> 通过（`tsc -b && vite build` 成功产出 `web/dist`）
  - `Set-Location web; npm test -- --run` -> 通过（39 test files / 156 tests passed）
  - 浏览器实测：使用独立临时端口与独立复制 SQLite 验证真实归档简报（`600121.SH` / 536 条归档来源）的站内预览弹窗、独立 HTML 研报及矢量 A4 PDF 分页输出，确认零乱码、封面/三列技术投票/多空双栏/折叠历史日线与压缩超长日线 ID 串表现正常。
- 对外接口 / 数据结构 / 配置变更（供另一 Agent 对接）：无后端接口、数据模型、依赖或锁文件变更。
- 遗留风险 / 待确认项：
  - `web/package.json` 中原有 `jspdf` 依赖本次遵循「未经确认不改依赖/锁文件」约束暂未卸载；若后续确认不再需要，可单独清理。
  - 若需要 Codex 做合并前二级 Code Review，可直接针对本次 `web/` + `docs/specs/` diff 审查。
