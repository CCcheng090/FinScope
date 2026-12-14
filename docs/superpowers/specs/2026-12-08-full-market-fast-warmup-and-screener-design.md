# 全量 A 股极速启动预热、人气个股展示与零按钮秒开筛选台设计

> 日期：2026-12-08  
> 范围：后端存储宽表、横截面批量采集、FastAPI 启动自动预热、非自选股工作台解绑、后台异步研究简报、首页 UI 去按钮化与 5,000+ 只全量筛选。

## 1. 问题与目标

当前首页存在三大体验障碍：
1. **首屏冗余工程按钮**：`根据当前缓存重新计算`、`运行确定性扫描`、`刷新沪深 300 数据` 名称冗长，新用户不知执行顺序，并被巨大的运维进度面板占据首屏。
2. **全量扫描耗时过长**：原有 300 只刷新按股票循环调用 15~30 个接口（含重复 300 次拉取全市场 `stock_basic`、`daily_basic`、`stock_yjyg_em` 及慢速个股新闻/软风险），耗时可达数十分钟。
3. **选股视野受限与卡顿风险**：首页表格仅展示少量自选股，沪深 300 仅在未过期（10 天内）且 ≥60 分时出现在轮播中，且非自选股无法直接按需刷新或生成研究简报。

**本阶段目标**：
- 首页彻底移除上述 3 个冗长按钮与运维大卡片（低频运维功能收归 `/operations`）。
- 启动后端后自动在后台执行 **横截面极速预热**（T0 约 3~5 秒全 A 股快照 + 人气榜出数，T1 约 10~30 秒完成全市场增量日线、估值分位、业绩预告、批量财务与确定性评分），绝不自动调用 LLM。
- 池子从沪深 300 扩展至 **全量 A 股（~5,300 只）**，首页顶部展示 **人气个股**，主区直接呈现支持即时搜索、行业/评级/风险过滤与服务端分页的满屏个股筛选台。
- 所有非 LLM 功能做到 **秒开零卡顿**（SQLite WAL + 物化宽表索引 `< 15ms` 响应）；点进单股工作台仅读缓存，点击单股刷新或生成简报时按需补齐单股细粒度证据；简报生成支持后台异步执行并通过站内通知提示完成。

## 2. 架构与安全边界

- **GET 严格零副作用**：所有浏览器 `GET` 请求仍仅读取本地 SQLite（或预热协调器的内存状态），绝不触发外部 Provider、扫描或 LLM；`test_get_no_side_effects.py` 全部保持通过。
- **启动预热可控隔离**：由 `Settings.auto_warmup`（环境变量 `FINSCOPE_AUTO_WARMUP`）控制。测试环境（`environment="test"`）或显式注入 `repository` 时默认关闭，避免影响单元测试或冷启动只读断言。
- **确定性与真实性不变**：不改变确定性评分公式、行业模板、硬风险熔断规则；任何未覆盖数据必须保持“未覆盖 / 数据缺失”，严禁伪造或用 Demo 数据补齐真实市场。
- **LLM 仍仅按需显式触发**：预热与浏览永不调用 LLM；点击“生成深度研究简报”后可通过 `async_mode=true` 在后台异步完成，不阻塞用户继续浏览其他股票。

## 3. 核心架构设计

### 3.1 SQLite 物化宽表与作业台账（`src/finscope/storage/sqlite.py`）
- 写连接开启 `PRAGMA journal_mode = WAL` + `PRAGMA synchronous = NORMAL` + `PRAGMA busy_timeout = 30000`。
- 新增三张表（向后兼容 `CREATE TABLE IF NOT EXISTS`，只读旧库查询缺失表时安全降级）：
  1. `stock_screener_snapshot`：全市场 5,300+ 只股票单行宽表（行情快照、行业、估值、人气排名、沪深 300/自选标记、关注分、评级、覆盖率、风险状态），配复合索引支撑 `< 15ms` 分页筛选排序。
  2. `hot_stocks`：首页人气个股缓存，支持 `popularity`（东财人气）、`amount`（成交额）、`gainers`（涨幅活跃）、`high_score`（高分优先）四类榜单。
  3. `research_jobs`：后台异步 LLM 研究简报任务台账（`queued / running / succeeded / failed`、阶段、`run_id`、`error_code`）。
- 新增 `latest_daily_bar_dates()` 单 SQL 聚合查询，消除 `read_models.overview()` 中逐股调用 `get_daily_bars()` 的 N+1 瓶颈。
- 新增批量写入方法（`upsert_securities_and_directory`、`save_scorecards_batch`、`save_industry_profiles_batch`、`save_valuation_snapshots_batch`、`save_financial_snapshots_batch`、`save_risk_snapshots_batch`、`bulk_upsert_screener_snapshots`）用于单事务高速落盘。

### 3.2 横截面极速同步与启动预热（`src/finscope/services/fast_market_sync.py`）
- **T0（~3~5 秒）**：
  1. 1 次全市场证券目录 + 行业 + ST 列表（Tushare `stock_basic` 主源 → Baostock / Spot 兜底）。
  2. 1 次全市场行情快照（AKShare 东财 → 腾讯 → Tushare 最新日线兜底）。
  3. 1 次东财人气榜（`stock_hot_rank_em`）+ 快照派生成交额/涨幅榜写入 `hot_stocks`。
  4. 立即刷出初始 `stock_screener_snapshot`，让首屏在 5 秒内可浏览筛选。
- **T1（~10~25 秒）**：
  1. **横截面增量日线**：按交易日调用 Tushare `daily(trade_date=YYYYMMDD)`（差 1~5 天仅 1~5 次；空库最多补近 65 个交易日并受控并发），1 次批量事务落盘。若未配 Tushare，跳过并诚实保留旧缓存或标记日线未覆盖。
  2. **1 次全市场估值同业分位**：1 次 Tushare `daily_basic(trade_date=latest)`（失败回退东财全市场一次拉取），内存中按精确行业分组一次性算出全部 ~5,300 只 PE/PB 同业分位（保留 `MIN_EFFECTIVE_PEERS=10` 契约与共享证据源）。
  3. **1 次全市场业绩预告**：`stock_yjyg_em` 1 次拉取分发，叠加 ST 名录生成全市场硬风险快照。
  4. **TTL 门控横截面财报**：若近 14 天已同步全市场批量财报则跳过；否则 2~3 次拉取东财全市场业绩报表与资产负债表（`stock_yjbb_em` + `stock_zcfz_em`），写入带来源审计的 `financial_snapshots`。
  5. **全市场内存确定性评分**：仅 6 次批量读取 SQLite，内存中为全部 ~5,300 只股运行 `score_stock()`，批量写回 `research_scorecards`、`stock_screener_snapshot` 与 `hot_stocks['high_score']`。
- **WarmupCoordinator**：进程内单飞调度器，维护实时阶段状态（`idle | syncing | ready | offline_cached | failed`），由 FastAPI `lifespan` 按需启动，也可由 `POST /api/v1/operations/warmup` 显式触发。

### 3.3 路由与单股按需深挖解绑
- 只读 GET 新增：
  - `GET /api/v1/stocks/screener`（全量分页筛选排序 + 行业清单 + 聚合统计）
  - `GET /api/v1/stocks/hot`（四维度人气个股）
  - `GET /api/v1/operations/warmup-status`（纯读预热状态与进度）
  - `GET /api/v1/research-runs/jobs` & `GET /api/v1/research-runs/jobs/{job_id}`（查询后台异步简报任务）
- 显式 POST 新增/增强：
  - `POST /api/v1/operations/warmup`（触发一次极速横截面预热）
  - `POST /api/v1/stocks/{ts_code}/refresh`、`intraday-bars/refresh`、`research-runs` 解除 `watchlist` 强绑定：只要股票存在于 `watchlist`、`securities` 或 `security_directory` 即可直接执行。
  - `POST /api/v1/stocks/{ts_code}/research-runs?async_mode=true` 立即返回 `queued + job_id`，后台线程先按需补齐该股新闻/公告/软风险等细粒度数据（如有必要且已配置源），再执行 LangGraph 简报生成与归档通知。

### 3.4 前端首页重设计与运维收口
- `OverviewPage.tsx`：
  - 删除 `根据当前缓存重新计算`、`运行确定性扫描`、`刷新沪深 300 数据` 三个按钮及整块沪深 300 刷新/扫描台账面板。
  - 顶部渲染 `WarmupStatusBar`（同步中显示阶段进度条并自动在 T0/T1 完成时刷新筛选表；就绪后仅一行轻量数据截至时间与极简 `↻` 图标按钮）。
  - 保留 4 列可点击联动筛选的统计指标卡。
  - 新增 `HotStocksStrip`（人气榜 / 成交额 / 涨幅活跃 / 高分优先横向卡片，点击秒开工作台，一键加自选）。
  - 新增 `StockScreenerTable`（默认展示 `全量 A 股`，支持切 `我的自选 / 沪深 300 / 高分优先 / 硬风险警示`，搜索、行业、评级、排序、排除硬风险与服务端分页，行内直达工作台或自选）。
- `OperationsPage.tsx`：收纳原有的手动缓存扫描、重算评分、手动全量预热与沪深 300 刷新台账。
- `WorkbenchPage.tsx`：支持非自选股展示一键“加入自选/移出自选”，点击“生成深度研究简报”走后台异步模式，提交后立即可继续自由浏览其他股票并实时追踪任务完成。
