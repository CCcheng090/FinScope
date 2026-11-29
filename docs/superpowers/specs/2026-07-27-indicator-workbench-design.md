# FinScope 指标与分时图设计

## 已确认的产品决定

- 采用方案 A：K 线主图叠加 MA/EMA；MACD、KDJ、成交量采用可切换副图；K 线与分时图互斥。
- A 股视觉惯例：上涨红色、下跌绿色，包含蜡烛、影线与成交量柱。
- 删除主图右侧的 MA 实时数值标签；数值只在鼠标十字光标 Tooltip 内展示。
- EMA、MACD、KDJ 由 SQLite 中已缓存的日线 OHLCV 本地计算，不参与确定性评分、风险熔断或 LLM 结论。
- 指标参数保存到浏览器本地，按股票代码隔离；不写入 SQLite，不跨设备同步。
- 分时数据由用户显式点“刷新分时数据”时调用 AKShare `stock_zh_a_hist_min_em` 获取并落 SQLite；任何页面加载、导航、参数变更和图表范围切换均只读缓存。
- 分时缓存缺失或 Provider 失败时，显示对应状态，不使用演示数据。

## 数据和接口边界

日线接口保留 `GET /api/v1/stocks/{ts_code}/daily-bars`。新增 `GET /api/v1/stocks/{ts_code}/intraday-bars?period=1|5|15|30|60&session_date=YYYY-MM-DD`，只读 SQLite；新增 `POST /api/v1/stocks/{ts_code}/intraday-bars/refresh`，显式请求 AKShare、验证字段并原子缓存。

SQLite 新增 `intraday_bars` 与 `intraday_cache_status`。每个分时条目保存代码、周期、交易日、时间戳、OHLCV 与来源 ID；刷新以“代码 + 周期 + 交易日”为原子替换单位。来源事实写入 `sources`，失败写入状态表而不删除最后一次有效缓存。

## 图表交互

- K 线模式：范围按钮控制日线；主图可选择 MA、EMA；副图在成交量、MACD、KDJ 中选择一个。
- 分时模式：周期为 1/5/15/30/60 分钟，图为价格线与成交量；若缓存不存在，展示“未覆盖”与显式刷新入口。
- 设置抽屉提供安全参数范围并有“恢复默认”。默认值：MA 5/20/60、EMA 12/26、MACD 12/26/9、KDJ 9/3/3。
- Tooltip 为按行彩点结构：时间、OHLCV、主图指标、当前副图指标；不使用 `innerHTML`，全部由 React 状态渲染。
