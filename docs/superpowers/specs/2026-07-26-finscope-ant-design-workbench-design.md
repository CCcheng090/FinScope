# FinScope Ant Design 研究工作台设计

## 目标

把已有 React 前端升级为桌面优先的金融研究工作台。界面遵循提供的 FinScope 原型：深蓝侧栏、浅灰工作区、白色信息面板、蓝紫显式操作色和稳定的绿色/琥珀/红色语义色。应用必须继续展示后端确定性结果，不能在浏览器评分或编造数据。

## 技术与边界

- React 18 + TypeScript + Vite；引入 Ant Design、ECharts、Lightweight Charts、Zustand。
- TanStack Query 仍负责所有服务端数据与显式 POST 操作的失效刷新。
- `VITE_DATA_MODE` 默认 `api`，只读 FastAPI；仅 `mock` 明确启用集中开发数据，并始终展示开发数据标记。
- GET 页面加载、路由切换和历史查看只读本地 API；刷新、扫描与生成简报为用户明确点击的 POST。
- FastAPI 缺少的评分趋势、同业比较、完整风险六维字段不在 API 模式下推断或伪造，统一显示“未覆盖/数据不足”。

## 路由与数据映射

| 页面 | 路由 | 数据与操作 |
|---|---|---|
| 今日候选 | `/candidates` | `GET /overview`，显式 `POST /scans/cache` |
| 单股研究 | `/watchlist/:tsCode` | `GET /stocks/:tsCode/workbench`，显式刷新/生成研究 |
| 结构化简报 | `/briefs/:briefId` | `GET /research-runs`、`GET /research-runs/:briefId` |
| 通知中心 | `/notifications` | `GET /notifications`、显式标记已读 |
| 系统设置 | `/settings` | `GET /operations/health`、`GET /operations/scans/latest` |

原 `/`、`/workbench/:tsCode`、`/research-runs`、`/operations` 等路径重定向到新信息架构，保持旧入口可用。

## 组件系统

- `AppShell`：224px 品牌侧栏、顶部状态栏、当前路由面包屑、未读通知数。
- `ScoreCard`：分数、评级、覆盖率、评分模式、硬风险状态与仅后端提供的因子贡献。
- `CandidateTable`：候选、筛选排序、风险状态、覆盖率、变化原因及进入工作台操作。
- `StockWorkbench`：Lightweight Charts K 线/MA/成交量；技术、基本面、估值、同业和风险卡片；后端缺失字段使用 DataStatus。
- `ResearchBrief`：冻结结论、Manager 待验证项、Bull/Bear 依据、时间线与来源审计。
- `EvidenceDrawer`：显示来源 ID、名称、发布日期、数据状态、引用关系和摘要。
- `DataStatus`：缓存、时间、来源可用性、缺失与操作失败。

## 可访问性与桌面布局

- 1440px、1600px 使用 12 栅格，内容最大宽度 1600px；侧栏固定，表格横向滚动而不截断中文或代码。
- 960px 以下侧栏可折叠；移动端不是本期优化目标，但保留可读降级。
- 所有颜色均搭配文字标签；“未发现已验证硬风险”与“未覆盖”明确区分。

## 验收

三个核心页面在 1440px/1600px 截图下符合统一层级；关键交互、加载、空、错误和数据不足有 UI；真实 API 默认无 Key；测试、类型检查、Lint、构建和 Playwright 通过。
