# 软风险数据覆盖设计

## 目标

在用户明确点击“强制刷新数据”时获取并缓存三类真实软风险来源：股权质押、股东变动、限售解禁；工作台据此清楚说明哪些软风险已核查、哪些来源不可用。页面加载、路由切换、缓存扫描均不访问外部 Provider。

## 已核验的来源

- AKShare `stock_gpzy_individual_pledge_ratio_detail_em(symbol)`：个股质押明细可用。
- AKShare `stock_shareholder_change_ths(symbol)`：股东变动可用。
- TuShare `share_float(ts_code)`：限售解禁明细可用。
- TuShare `pledge_stat`、`pledge_detail`、`stk_holdertrade`：当前账户不可用；AKShare 解禁汇总接口亦异常，均只记录为来源不可用，不伪造缺失数据。

## 数据边界

第一版只保存“来源可用性、查询时间、记录数、可追溯来源”。不把质押明细、股东变动或解禁规模自动转换为评分扣分，不影响确定性评分、评级、风险熔断或 LLM 输入。原因是各数据源尚未提供统一、稳定、可复核的严重度阈值。

现有硬风险检查仍保持不变；软风险数据仅用于补齐风险状态卡的核查范围。读取页面只读取 SQLite 缓存。

## 响应与界面

`workbench.risk.soft_risk_coverage` 返回三项：`key`、`name`、`state`、`summary`、`source_ids`。状态只允许“已核查”“来源不可用”“未覆盖”。当至少一个来源完成查询时，风险卡不再把“没有扣分记录”误写成数据缺失；它改为显示已覆盖范围与未覆盖项。

## 验收

1. 手工刷新路径能写入三项来源状态和来源证据。
2. API 读取路径不触发 AKShare、TuShare 或 LLM。
3. Provider 异常时返回“来源不可用”，不产生扣分或“无风险”结论。
4. 后端单元/API 回归与前端类型检查、构建通过。
