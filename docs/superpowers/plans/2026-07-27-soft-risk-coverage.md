# 软风险数据覆盖 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在显式数据刷新中缓存质押、股东变动和限售解禁的真实覆盖事实，并向风险状态卡返回清晰的覆盖说明。

**Architecture:** 新建只负责 Provider 适配的软风险服务；它生成 `SourceReference` 和 `SourceStatus`，不生成评分扣分。`ResearchActionService._refresh_market_facts` 只在用户操作路径调用该服务并持久化结果；`read_models.workbench` 只从 SQLite 状态投影 `soft_risk_coverage`。

**Tech Stack:** Python、AKShare、TuShare、FastAPI、SQLite、pytest、React/TypeScript。

---

### Task 1: 软风险 Provider 的来源事实

**Files:**
- Create: `src/finscope/services/soft_risk_facts.py`
- Create: `tests/test_soft_risk_facts.py`

- [x] **Step 1: 写出失败测试**

```python
facts = SoftRiskFactsProvider(tushare_client=fake_tushare, akshare_module=fake_akshare).fetch("002354.SZ")
assert [item.endpoint for item in facts.statuses] == ["individual_pledge", "shareholder_change", "share_float"]
assert all(item.availability is FactAvailability.AVAILABLE for item in facts.statuses)
assert len(facts.sources) == 3
```

- [x] **Step 2: 运行失败测试**

Run: `$env:PYTHONPATH="$PWD\\src"; python -m pytest tests\\test_soft_risk_facts.py -q --basetemp .tmp-soft-risk-red -p no:cacheprovider`

Expected: FAIL because `SoftRiskFactsProvider` does not yet exist.

- [x] **Step 3: 实现最小 Provider**

```python
class SoftRiskFactsProvider:
    def fetch(self, ts_code: str, *, checked_at: datetime | None = None) -> SoftRiskFacts:
        # AKShare: individual pledge and shareholder change; TuShare: share_float.
        # A failed request emits SourceStatus(... UNAVAILABLE, error_code="request_failed").
        # A successful empty frame emits EMPTY; neither state creates a penalty.
```

- [x] **Step 4: 运行 Provider 测试**

Run: `$env:PYTHONPATH="$PWD\\src"; python -m pytest tests\\test_soft_risk_facts.py -q --basetemp .tmp-soft-risk-green -p no:cacheprovider`

Expected: PASS.

### Task 2: 显式刷新持久化与读取投影

**Files:**
- Modify: `src/finscope/services/actions.py`
- Modify: `src/finscope/services/read_models.py`
- Modify: `tests/api/test_actions.py`
- Modify: `tests/api/test_read_api_quality.py`

- [x] **Step 1: 写出 API 读取失败测试**

```python
risk = workbench(repository, "002354.SZ")["risk"]
assert risk["soft_risk_coverage"]["state"] == "部分已核查"
assert risk["soft_risk_coverage"]["items"][0]["name"] == "股权质押"
```

- [x] **Step 2: 运行失败测试**

Run: `$env:PYTHONPATH="$PWD\\src"; python -m pytest tests\\api\\test_read_api_quality.py -q --basetemp .tmp-soft-risk-read-red -p no:cacheprovider`

Expected: FAIL because `soft_risk_coverage` is absent.

- [x] **Step 3: 实现刷新和只读投影**

```python
soft_risk_facts = SoftRiskFactsProvider(client=tushare.pro_api(token)).fetch(ts_code)
self.repository.upsert_sources(soft_risk_facts.sources)
for status in soft_risk_facts.statuses:
    self.repository.save_source_status(status)
```

`_risk_read_model` 以 `source_statuses` 投影“已核查/部分已核查/未覆盖”，不得因为空的 `verified_penalties` 追加“缺少已验证软风险扣分记录”。

- [x] **Step 4: 运行 API 测试**

Run: `$env:PYTHONPATH="$PWD\\src"; python -m pytest tests\\api\\test_actions.py tests\\api\\test_read_api_quality.py -q --basetemp .tmp-soft-risk-api-green -p no:cacheprovider`

Expected: PASS.

### Task 3: 风险卡展示与回归验收

**Files:**
- Modify: `web/src/features/research/WorkbenchPage.tsx`
- Modify: `web/src/types/api.ts`
- Test: `web/src/features/research/workbenchArchive.test.tsx`

- [x] **Step 1: 写出失败类型/组件测试**

```tsx
expect(screen.getByText('软风险核查范围')).toBeInTheDocument()
expect(screen.getByText('股权质押：已核查')).toBeInTheDocument()
```

- [x] **Step 2: 实现只读显示**

```tsx
<Descriptions.Item label="软风险核查范围">
  {coverage.items.map((item) => `${item.name}：${item.state}`).join('；')}
</Descriptions.Item>
```

- [x] **Step 3: 运行完整验收**

Run: `$env:PYTHONPATH="$PWD\\src"; python -m pytest tests\\test_soft_risk_facts.py tests\\api\\test_actions.py tests\\api\\test_read_api_quality.py -q --basetemp .tmp-soft-risk-suite -p no:cacheprovider; Set-Location web; npm run typecheck; npm run build`

Expected: 所有命令退出码为 0。
