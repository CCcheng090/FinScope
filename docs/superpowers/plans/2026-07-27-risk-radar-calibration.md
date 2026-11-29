# 五维风险雷达校准 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将风险雷达的五项指标改为来源可审计、数据缺失不误判、且具有连续区分度的风险刻度。

**Architecture:** 后端仅从 SQLite 已缓存的日线、财务快照和风险核查快照计算雷达值。硬风险与公告事件属于事实核查轴，保留严格的命中/未命中语义；业绩、财务与市场属于连续量化轴，分别由财务指标与日线统计量组成。前端只消费既有 `risk.radar` 响应，不计算风险值。

**Tech Stack:** Python、FastAPI、Pydantic、pytest、React、TypeScript、ECharts。

---

### Task 1: 锁定财务和业绩连续评分

**Files:**
- Modify: `src/finscope/services/risk_radar.py`
- Modify: `tests/test_risk_radar.py`

- [x] **Step 1: 写出恶化业绩的失败测试**

```python
financial = _financial().model_copy(
    update={"revenue_yoy": -30, "net_profit_yoy": -80, "net_profit_margin": -5}
)
earnings = next(point for point in build_risk_radar(
    bars=_bars(), financial=financial, risk_snapshot=_risk_snapshot()
) if point.key == "earnings")
assert earnings.value is not None and earnings.value > 50
```

- [x] **Step 2: 运行失败测试**

Run: `$env:PYTHONPATH="$PWD\\src"; python -m pytest tests\\test_risk_radar.py::test_earnings_axis_rises_when_a_verified_absent_forecast_is_paired_with_deteriorating_results -q --basetemp .tmp-risk-earnings-red -p no:cacheprovider`

Expected: 旧固定低风险实现失败，或当前未完成实现抛出断言/类型错误。

- [x] **Step 3: 实现最小连续评分**

```python
revenue_risk = _clamp(-float(revenue_yoy) / 40 * 20, maximum=20)
profit_risk = _clamp(-float(profit_yoy) / 100 * 45, maximum=45)
margin_risk = _clamp(-float(margin) / 10 * 15, maximum=15)
value = round(_clamp(float(point.value) + revenue_risk + profit_risk + margin_risk), 1)
```

`_financial_point` 必须在字段完整后计算：负债率最多 35、流动比率最多 20、速动比率最多 15、现金比率最多 10、经营现金流为负 20，并加 5 的“已核查但非零风险”基线；缺字段返回 `not_covered`。

- [x] **Step 4: 运行单元测试**

Run: `$env:PYTHONPATH="$PWD\\src"; python -m pytest tests\\test_risk_radar.py -q --basetemp .tmp-risk-financial-green -p no:cacheprovider`

Expected: 全部通过。

### Task 2: 校准市场波动并避免封顶聚集

**Files:**
- Modify: `src/finscope/services/risk_radar.py`
- Modify: `tests/test_risk_radar.py`

- [x] **Step 1: 保留高波动但非 100 的测试**

```python
points = build_risk_radar(bars=_bars(), financial=_financial(), risk_snapshot=_risk_snapshot())
assert 50 < points[3].value < 90
```

- [x] **Step 2: 实现连续市场风险函数**

```python
volatility_risk = _clamp((annualized_volatility - 20) / 160 * 55, maximum=55)
drawdown_risk = _clamp(max_drawdown / 50 * 35, maximum=35)
volume_risk = _clamp(abs(log(volume_ratio)) / log(4) * 10, maximum=10)
value = round(volatility_risk + drawdown_risk + volume_risk, 1)
```

近 20 日缓存不足或收益序列不完整必须继续返回 `value=None`，不以 0 代替。

- [x] **Step 3: 运行测试**

Run: `$env:PYTHONPATH="$PWD\\src"; python -m pytest tests\\test_risk_radar.py -q --basetemp .tmp-risk-market-green -p no:cacheprovider`

Expected: 全部通过，高波动测试值在 50 到 90 之间。

### Task 3: 回归验收 API 和前端

**Files:**
- Verify: `tests/test_risk_checks.py`
- Verify: `tests/api/test_read_api_quality.py`
- Verify: `tests/api/test_actions.py`
- Verify: `web/src/components/charts/OptionalRadarChart.tsx`

- [x] **Step 1: 运行后端回归测试**

Run: `$env:PYTHONPATH="$PWD\\src"; python -m pytest tests\\test_risk_radar.py tests\\test_risk_checks.py tests\\api\\test_read_api_quality.py tests\\api\\test_actions.py -q --basetemp .tmp-risk-suite -p no:cacheprovider`

Expected: 全部通过。

- [x] **Step 2: 重启 FastAPI 并检查实际缓存响应**

Run: `Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/v1/stocks/002354.SZ/workbench' -TimeoutSec 10 | Select-Object -ExpandProperty data | Select-Object -ExpandProperty risk | Select-Object -ExpandProperty radar`

Expected: 返回恰好五项；每项均带 `name`、`state`、`summary` 与 `source_ids`；未覆盖项目的值为 `null`。

- [x] **Step 3: 运行前端质量检查**

Run: `npm run test -- --run src/components/charts/OptionalRadarChart.test.tsx; npm run typecheck; npm run build`

Expected: 三条命令成功；雷达未覆盖时显示未覆盖说明而不将其画为低风险。
