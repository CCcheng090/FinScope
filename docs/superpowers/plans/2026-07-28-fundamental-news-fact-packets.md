# 基本面与新闻 Agent 事实包 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 SQLite 中已保存的基本面、估值、公告和新闻资料构建为可审计、可冻结的基本面与新闻事实包，供对应 Agent 及 Bull/Bear/Manager 分析。

**Architecture:** 事实包为纯缓存读取层，不请求任何 Provider。生成简报动作一次性组装技术、基本面、新闻三类补充证据；研究边界按专业角色授权，现有评分卡与页面读模型不变。

**Tech Stack:** Python 3.13、Pydantic、SQLite、FastAPI、LangGraph/LLM、pytest。

---

### Task 1: 基本面事实包与派生来源

**Files:**
- Create: `src/finscope/services/fundamental_research_facts.py`
- Test: `tests/test_fundamental_research_facts.py`

- [ ] **Step 1: 编写失败测试**

```python
def test_fundamental_snapshot_contains_cached_financial_valuation_and_coverage() -> None:
    evidence = build_fundamental_research_evidence(financial, valuation, industry, statuses)
    assert evidence.snapshot.profitability.roe == 10.02
    assert evidence.snapshot.valuation.pe_ttm == 16.27
    assert evidence.snapshot.coverage.profitability.state == "可用"
    assert evidence.snapshot.coverage.valuation.state == "部分可用"
    assert evidence.source.source_id.startswith("derived-fundamental-")

def test_missing_or_stale_financial_data_is_disclosed_not_zero_filled() -> None:
    evidence = build_fundamental_research_evidence(None, None, None, ())
    assert evidence.snapshot.profitability.roe is None
    assert evidence.snapshot.coverage.profitability.state == "未覆盖"
    assert "财务快照未覆盖" in evidence.data_gaps
```

- [ ] **Step 2: 运行确认红灯**

Run: `python -m pytest tests/test_fundamental_research_facts.py -q --basetemp $env:TEMP\finscope-fundamental-red -p no:cacheprovider`

Expected: FAIL，模块或构造函数不存在。

- [ ] **Step 3: 实现纯缓存基本面快照**

```python
@dataclass(frozen=True)
class FundamentalResearchEvidence:
    snapshot: FundamentalSnapshot
    source: SourceReference
    raw_sources: tuple[SourceReference, ...]
    data_gaps: tuple[str, ...]

def build_fundamental_research_evidence(*, financial, valuation, industry, statuses, sources):
    # 仅映射已保存的来源验证字段；不导入 Provider、不进行网络访问。
```

按来源状态生成估值、盈利、财务健康、行业模板、数据时效五类独立状态及原因。派生来源须列明报告期、指标口径与来源状态。

- [ ] **Step 4: 运行确认绿灯**

Run: `python -m pytest tests/test_fundamental_research_facts.py -q --basetemp $env:TEMP\finscope-fundamental-green -p no:cacheprovider`

Expected: PASS。

### Task 2: 新闻事实包与派生来源

**Files:**
- Create: `src/finscope/services/news_research_facts.py`
- Test: `tests/test_news_research_facts.py`

- [ ] **Step 1: 编写失败测试**

```python
def test_news_snapshot_preserves_cached_events_and_source_classes() -> None:
    evidence = build_news_research_evidence(events, sources, statuses)
    assert evidence.snapshot.counts.announcements == 1
    assert evidence.snapshot.counts.performance_forecasts == 1
    assert evidence.snapshot.counts.news == 1
    assert evidence.snapshot.coverage.announcements.state == "可用"

def test_missing_event_scope_is_not_presented_as_no_negative_news() -> None:
    evidence = build_news_research_evidence((), (), unavailable_statuses)
    assert evidence.snapshot.coverage.announcements.state == "来源不可用"
    assert "公告来源不可用" in evidence.data_gaps
    assert "无负面公告" not in evidence.source.excerpt
```

- [ ] **Step 2: 运行确认红灯**

Run: `python -m pytest tests/test_news_research_facts.py -q --basetemp $env:TEMP\finscope-news-red -p no:cacheprovider`

Expected: FAIL，模块或构造函数不存在。

- [ ] **Step 3: 实现纯缓存新闻快照**

```python
def build_news_research_evidence(*, events, sources, statuses) -> NewsResearchEvidence:
    # 将已保存事件按 company_announcement/performance_forecast/company_news 分类；
    # 保留标题、时间、来源、链接、摘要和 source_id，不执行抓取。
```

事件快照与派生来源必须分别披露公告、业绩预告、个股新闻、事件时效四类覆盖状态与原因。普通新闻只作为事实来源，不生成硬风险结论。

- [ ] **Step 4: 运行确认绿灯**

Run: `python -m pytest tests/test_news_research_facts.py -q --basetemp $env:TEMP\finscope-news-green -p no:cacheprovider`

Expected: PASS。

### Task 3: 研究边界、专业授权与显式生成接线

**Files:**
- Modify: `src/finscope/services/scorecard_research.py`
- Modify: `src/finscope/research/contracts.py`
- Modify: `src/finscope/services/actions.py`
- Modify: `src/finscope/agents/llm_nodes.py`
- Test: `tests/test_p3_research_boundary.py`
- Test: `tests/test_p3_scorecard_research_context.py`
- Test: `tests/api/test_actions.py`

- [ ] **Step 1: 编写失败测试**

```python
def test_fundamental_and_news_agents_receive_only_their_frozen_fact_sources() -> None:
    boundary = context.boundary()
    assert fundamental_source_id in boundary.allowed_source_ids_for("fundamental_analyst", source_map)
    assert news_source_id in boundary.allowed_source_ids_for("news_event_analyst", source_map)

def test_generate_research_builds_cache_only_fundamental_and_news_evidence(service) -> None:
    outcome = service.generate_research("000001.SZ")
    assert outcome.status == "succeeded"
    assert provider_spy.calls == []
```

- [ ] **Step 2: 运行确认红灯**

Run: `python -m pytest tests/test_p3_research_boundary.py tests/test_p3_scorecard_research_context.py tests/api/test_actions.py -q --basetemp $env:TEMP\finscope-fact-boundary-red -p no:cacheprovider`

Expected: FAIL，补充来源尚未被基本面/新闻角色授权或动作未构建事实包。

- [ ] **Step 3: 实现生成时缓存组装与角色约束**

```python
context = build_scorecard_research_context(
    repository, scorecard, entry.name,
    technical_evidence=technical_evidence,
    fundamental_evidence=fundamental_evidence,
    news_evidence=news_evidence,
)
```

`generate_research` 只调用 repository 的财务、估值、行业、事件、来源和来源状态读取方法；不调用刷新服务或 Provider。边界对 `fundamental_analyst` 增加基本面补充来源，对 `news_event_analyst` 增加新闻补充来源。更新两角色指令为“事实/报告期或时间 → 覆盖状态 → 解释 → 失效条件”，禁止把缺失说成无风险或给交易建议。

- [ ] **Step 4: 运行确认绿灯**

Run: `python -m pytest tests/test_p3_research_boundary.py tests/test_p3_scorecard_research_context.py tests/api/test_actions.py -q --basetemp $env:TEMP\finscope-fact-boundary-green -p no:cacheprovider`

Expected: PASS。

### Task 4: 冻结归档与全量验收

**Files:**
- Test: `tests/test_p3_research_history.py`
- Test: `tests/api/test_research.py`

- [ ] **Step 1: 编写失败测试**

```python
def test_archive_retains_generation_time_fundamental_and_news_packets(repository) -> None:
    run = repository.get_scorecard_research_run(run_id)
    assert "fundamental_snapshot_json" in run.brief.event
    assert "news_snapshot_json" in run.brief.event
    assert frozen_financial_source_id in run.snapshot["sources"]
    assert frozen_news_source_id in run.snapshot["sources"]
```

- [ ] **Step 2: 运行确认红灯**

Run: `python -m pytest tests/test_p3_research_history.py tests/api/test_research.py -q --basetemp $env:TEMP\finscope-fact-archive-red -p no:cacheprovider`

Expected: FAIL，事实包或原始来源尚未冻结。

- [ ] **Step 3: 最小化完成归档元数据和来源快照连通性**

复用已有研究运行快照，不新增前端 API，不用当前缓存回填历史简报。将 `fundamental_snapshot_json` 与 `news_snapshot_json` 存入生成时事件元数据，原始来源与派生来源进入冻结 sources。

- [ ] **Step 4: 执行验收**

Run: `python -m pytest tests/test_fundamental_research_facts.py tests/test_news_research_facts.py tests/test_p3_research_boundary.py tests/test_p3_research_context.py tests/api/test_actions.py tests/test_p3_research_history.py tests/api/test_research.py -q --basetemp $env:TEMP\finscope-fact-suite -p no:cacheprovider`

Expected: PASS。

Run: `python -m pytest -q --basetemp $env:TEMP\finscope-fact-full -p no:cacheprovider`

Expected: PASS，无评分、风险控制、历史归档或前端接口回归。
