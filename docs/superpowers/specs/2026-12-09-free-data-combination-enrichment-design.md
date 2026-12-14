# 免费数据源组合增强与简报前置按需补全设计

> 日期：2026-12-09  
> 范围：Baostock 免费财务第三级兜底、CNINFO 巨潮官方公告优先接入、AKShare 1.20.45+ 资金流改名兼容、异步简报前置按需补全修复、避免启动预热触发东财 `push2` 限流。

## 1. 实测根因

在无高积分 Tushare 账号（基础号仅 `daily` 正常，`fina_indicator`/`moneyflow`/`forecast`/`anns_d`/`pledge_stat` 无权限，`daily_basic` 限频 1 次/小时）的情况下，实测 `002131.SZ` 生成简报覆盖率仅 40%，存在 4 个具体代码与接口原因：
1. `ActionService.generate_research(..., enrich_if_needed=True)` 未调用 `_refresh_financial()`，且遇到零星历史事件即跳过公告/新闻刷新，导致免费可拉的最新三季报（`2026-09-30`）根本没有触发获取。
2. `AKShareMarketFactsProvider.fetch_announcements()` 在 `stock_individual_notice_report` 失败后回退到仅查“当日全市场”的 `stock_notice_report`，当日无公告即返回 `EMPTY`，从未真正走到能返回近 90 天官方公告与原文链接的 `stock_zh_a_disclosure_report_cninfo`。
3. `AKShareMoneyFlowAdapter` 仍调用已废弃的 `stock_individual_fund_flow(stock=...)`，在 AKShare `1.20.45+` 中已更名为 `stock_fund_flow_individual_hist_em(symbol=...)`。
4. 启动全市场预热优先请求分页 27 次的 `stock_zh_a_spot_em`，易触发东方财富 `push2` 临时 IP 限流，连带影响单股资金流与估值回退。

## 2. 免费组合架构方案

1. **三层单股财务回退链（`Tushare → AKShare → Baostock`）**
   - 新增 `src/finscope/services/baostock_financial.py`（`BaostockFinancialProvider`），基于 Baostock 官方免费季度接口（`query_profit_data`、`query_growth_data`、`query_balance_data`、`query_cash_flow_data`）提取最新已披露报告期财务指标，保留完整 `SourceReference` 与报告期/发布日审计信息，缺失字段如实置 `None` 绝不伪造。
   - `FinancialRefreshService` 支持多级 `extra_fallbacks`；当未配置 Tushare 时直接走 `AKShare → Baostock`。
2. **CNINFO 官方公告稳定回退**
   - 在 `AKShareMarketFactsProvider.fetch_announcements()` 中，当 `stock_individual_notice_report` 不可用或 `stock_notice_report` 返回 0 条目标股公告时，自动回退调用 `stock_zh_a_disclosure_report_cninfo`（90 天窗口，兼容带/不带 `market="沪深京"` 参数签名），直接获取官方公告与 PDF 链接。
3. **AKShare 1.20.45+ 资金流接口兼容**
   - `AKShareMoneyFlowAdapter` 优先调用 `stock_fund_flow_individual_hist_em(symbol=code, market=exchange)`，不存在时兼容旧版 `stock_individual_fund_flow(stock=code, market=exchange)`。
4. **单股刷新与简报前置按需补全闭环**
   - `ActionService.refresh_stock()` 在未配置 Tushare 时不直接返回 `provider_not_configured`，改为复用免费链路（AKShare 行情/财务/公告/新闻/软风险 + Baostock 财务 + 腾讯/东财/新浪估值）。
   - `ActionService.generate_research(..., enrich_if_needed=True)` 在构建冻结证据包前，按缺口精准补齐：
     - 缺财报或财报超过 180 天/缺核心字段 → 调 `_refresh_financial()`；
     - 缺官方公告、行业、估值或硬风险快照 → 调 `_refresh_market_facts()`；
     - 缺软风险核查状态 → 调 `_refresh_soft_risk_facts()`；
     - 补齐后立即重算该股确定性评分卡并同步筛选宽表行。
5. **保护东财 `push2` 不被启动预热误封，并加速估值分位与单股并行刷新**
   - `FastMarketSyncService._fetch_full_market_spot()` 优先使用腾讯行情 `stock_zh_a_spot_tx`，仅失败时再回退 `stock_zh_a_spot_em`；未配 Tushare 时自动用 Baostock 补齐免费全市场行业分类。
   - `SinaValuationUniverseProvider` 支持 6 并发分页与 30 分钟进程内缓存，`FastMarketSyncService._sync_valuation_cross_section()` 与 `ActionService._enrich_tushare_valuation()` 优先复用本地已验证同行估值分位（`_enrich_valuation_from_cached_peers`），未覆盖时自动回退东财/新浪；单股刷新保留 5 天内已验证同行估值分位不被原始 PE/PB 覆盖。
   - `ActionService.refresh_stock()` 并行执行财务、市场事实与软风险刷新，`_refresh_market_facts()` 并行拉取公司档案/CNINFO 公告/业绩预告（含 Q4 报告期修正与 30 分钟缓存）/新闻，软风险 3 路并发并受 10 秒超时保护。
