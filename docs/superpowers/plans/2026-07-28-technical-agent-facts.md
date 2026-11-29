# 技术 Agent 事实包 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在用户主动生成研究简报时，把真实日线计算的技术指标和 Tushare→AKShare 资金流事实以可审计证据提供给技术 Agent 及后续 Agent。

**Architecture:** 后端以不可变技术事实包补充既有评分卡研究边界；评分卡本身不变。资金流仅由生成简报动作显式请求，日线指标仅由 SQLite 缓存计算，所有来源与缺失状态会冻结在归档简报中。

**Tech Stack:** Python 3.13、Pydantic、FastAPI、SQLite、Tushare、AKShare、LangGraph/LLM 工作流、pytest。

---

## 文件结构

- Create: `src/finscope/services/technical_research_facts.py` — 日线技术指标与资金流的不可变事实模型、Provider 映射和派生证据。
- Modify: `src/finscope/research/contracts.py` — 允许技术 Agent 读取已冻结的补充技术来源，并将其纳入边界指纹。
- Modify: `src/finscope/services/scorecard_research.py` — 将补充技术来源、缺口和快照安全并入研究上下文。
- Modify: `src/finscope/services/actions.py` — 只在 `generate_research` 中读取缓存日线并调用资金流回退链。
- Modify: `src/finscope/agents/llm_nodes.py` — 强制技术 Agent 先列事实数值与覆盖状态，禁止虚构资金流。
- Test: `tests/test_technical_research_facts.py`、`tests/test_p3_research_boundary.py`、`tests/test_p3_scorecard_research_context.py`、`tests/test_actions_research.py`。

### Task 1: 确定性技术事实包

**Files:**
- Create: `src/finscope/services/technical_research_facts.py`
- Test: `tests/test_technical_research_facts.py`

- [ ] **Step 1: 写入 MA、MACD、量比和数据不足的失败测试**

```python
def test_daily_bars_build_auditable_technical_snapshot() -> None:
    snapshot = build_technical_snapshot(bars)
    assert snapshot.moving_averages.ma5 == pytest.approx(58.0)
    assert snapshot.moving_averages.ma20 is not None
    assert snapshot.moving_averages.ma60 is not None
    assert snapshot.macd.dif is not None
    assert snapshot.volume.latest_volume == 600.0
    assert snapshot.volume.volume_ratio_5d == pytest.approx(1.2)
    assert snapshot.coverage.money_flow == "未覆盖"
    assert snapshot.daily_source_ids[-1] == "tushare-daily-000001.SZ-20260728"

def test_insufficient_daily_bars_never_invents_ma60_or_macd() -> None:
    snapshot = build_technical_snapshot(short_bars)
    assert snapshot.moving_averages.ma60 is None
    assert snapshot.macd.dif is None
    assert "日线不足60根" in snapshot.data_gaps
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_technical_research_facts.py -q`

Expected: FAIL，提示 `technical_research_facts` 或 `build_technical_snapshot` 尚不存在。

- [ ] **Step 3: 实现最小不可变技术事实模型与计算器**

```python
@dataclass(frozen=True)
class TechnicalSnapshot:
    as_of: datetime | None
    bar_count: int
    daily_source_ids: tuple[str, ...]
    moving_averages: MovingAverageFacts
    macd: MacdFacts
    volume: VolumeFacts
    money_flow: MoneyFlowFacts
    data_gaps: tuple[str, ...]

def build_technical_snapshot(bars: Sequence[DailyBar]) -> TechnicalSnapshot:
    ordered = tuple(sorted(bars, key=lambda bar: bar.traded_at))
    # 仅按已缓存的真实 close/high/low/volume 计算；不足窗口返回 None 和明确缺口。
```

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_technical_research_facts.py -q`

Expected: PASS。

### Task 2: 资金流 Provider 回退与来源证据

**Files:**
- Modify: `src/finscope/services/technical_research_facts.py`
- Test: `tests/test_technical_research_facts.py`

- [ ] **Step 1: 写入 Tushare 优先、AKShare 回退和双失败透明披露的失败测试**

```python
def test_money_flow_uses_akshare_only_after_tushare_unavailable() -> None:
    result = collect_money_flow("000001.SZ", tushare=FailingTushare(), akshare=AkShareFlowStub())
    assert result.provider == "AKShare"
    assert result.coverage == "可用"
    assert result.source.source_id.startswith("akshare-moneyflow-")

def test_money_flow_failure_is_not_reported_as_neutral_flow() -> None:
    result = collect_money_flow("000001.SZ", tushare=FailingTushare(), akshare=FailingAkShare())
    assert result.coverage == "未覆盖"
    assert result.main_net_inflow is None
    assert "来源不可用" in result.data_gap
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_technical_research_facts.py -q`

Expected: FAIL，资金流收集器尚不存在。

- [ ] **Step 3: 实现字段验证、时间筛选和回退链**

```python
def collect_money_flow(ts_code: str, *, tushare: Any | None, akshare: Any | None, checked_at: datetime) -> MoneyFlowCollection:
    for provider in (tushare, akshare):
        result = provider.fetch(ts_code, checked_at=checked_at) if provider else None
        if result and result.coverage == "可用":
            return result
    return MoneyFlowCollection.uncovered(ts_code, checked_at, "资金流来源不可用")
```

实现要求：Tushare `moneyflow` 映射主力/大单/超大单净流入；AKShare 只映射其明确返回且口径可确认的字段。不得把不同 Provider 的不等价字段混合；每次成功映射创建 `SourceReference`，来源文本包含 Provider、数据日期、单位和字段口径。

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_technical_research_facts.py -q`

Expected: PASS。

### Task 3: 冻结研究边界与技术 Agent 证据权限

**Files:**
- Modify: `src/finscope/research/contracts.py`
- Modify: `src/finscope/services/scorecard_research.py`
- Test: `tests/test_p3_research_boundary.py`
- Test: `tests/test_p3_scorecard_research_context.py`

- [ ] **Step 1: 写入补充技术来源只能被技术 Agent 和后续辩论角色读取的失败测试**

```python
def test_boundary_freezes_supplemental_technical_sources() -> None:
    boundary = ScorecardResearchBoundary.create(
        scorecard=card, scorecard_id="scorecard-1",
        resolved_source_ids=("daily-1", "technical-snapshot-1"),
        supplemental_source_ids_by_agent={"technical_analyst": ("technical-snapshot-1",)},
    )
    assert boundary.allowed_source_ids_for("technical_analyst", sources) == ("daily-1", "technical-snapshot-1")
    assert "technical-snapshot-1" in boundary.frozen_evidence_ids()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_p3_research_boundary.py tests/test_p3_scorecard_research_context.py -q`

Expected: FAIL，边界尚不认识补充技术来源。

- [ ] **Step 3: 让边界指纹、可用来源和上下文同步扩展**

```python
supplemental_source_ids_by_agent: dict[str, tuple[str, ...]] = Field(default_factory=dict)

if agent_name == "technical_analyst":
    allowed = factor_sources("technical") | set(self.supplemental_source_ids_by_agent.get(agent_name, ()))
```

`build_scorecard_research_context` 接受 `TechnicalResearchEvidence`，将派生技术来源、资金流来源和其 `data_gaps` 合并进上下文、事件来源及边界；不得修改 `ResearchScorecard`。

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_p3_research_boundary.py tests/test_p3_scorecard_research_context.py -q`

Expected: PASS。

### Task 4: 仅在生成简报时接入并冻结技术事实

**Files:**
- Modify: `src/finscope/services/actions.py`
- Modify: `src/finscope/agents/llm_nodes.py`
- Test: `tests/test_actions_research.py`
- Test: `tests/test_agents_offline.py`

- [ ] **Step 1: 写入动作边界和技术 Agent 输出要求的失败测试**

```python
def test_generate_research_collects_money_flow_only_for_explicit_action(service) -> None:
    outcome = service.generate_research("000001.SZ")
    assert outcome.status == "succeeded"
    assert service.money_flow_collector.calls == ["000001.SZ"]

def test_technical_instruction_requires_numeric_facts_and_discloses_gaps() -> None:
    prompt = make_llm_nodes(...).technical_prompt
    assert "MA5" in prompt and "MACD" in prompt and "资金流未覆盖" in prompt
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_actions_research.py tests/test_agents_offline.py -q`

Expected: FAIL，动作尚未收集技术事实，技术 Agent 指令尚未要求指标数值。

- [ ] **Step 3: 在研究生成入口连接缓存日线、资金流和上下文**

```python
bars = self.repository.list_daily_bars(ts_code)
technical_evidence = build_technical_research_evidence(
    ts_code, bars, settings=self.settings, checked_at=datetime.now(),
)
context = build_scorecard_research_context(
    self.repository, scorecard, entry.name, technical_evidence=technical_evidence,
)
```

只在 `generate_research` 调用上述收集器；缓存扫描、页面 GET、历史简报 GET 不得调用。更新 `technical_analyst` 指令，要求按“指标数值 → 趋势/量价/资金流解释 → 数据缺口与失效条件”输出，禁止把未覆盖资金流表述为主力中性或无风险。

- [ ] **Step 4: 运行测试确认通过**

Run: `python -m pytest tests/test_actions_research.py tests/test_agents_offline.py -q`

Expected: PASS。

### Task 5: 归档、回归和真实接口安全验收

**Files:**
- Test: `tests/test_p3_research_history.py`
- Test: `tests/api/test_research.py`

- [ ] **Step 1: 写入归档不回填与 Provider 失败可生成简报的失败测试**

```python
def test_archived_brief_keeps_generation_time_technical_snapshot(repository) -> None:
    run = repository.get_scorecard_research_run(run_id)
    assert "technical-snapshot" in run.snapshot["sources"]
    assert run.snapshot["sources"]["technical-snapshot-1"]["excerpt"] == saved_excerpt

def test_money_flow_unavailable_does_not_block_daily_based_research(service) -> None:
    outcome = service.generate_research("000001.SZ")
    assert outcome.status == "succeeded"
    assert "资金流来源不可用" in saved_snapshot_gaps()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `python -m pytest tests/test_p3_research_history.py tests/api/test_research.py -q`

Expected: FAIL，技术快照尚未冻结或缺失未被持久化。

- [ ] **Step 3: 实现归档断言所需的最小持久化连通性**

复用既有 `save_scorecard_research_run` 来源快照机制，不新增演示数据或前端 API。确保来源快照的 `source_id`、标题、发布日期、摘要和生成时数据缺口可由历史简报读取。

- [ ] **Step 4: 执行分层和全量验收**

Run: `python -m pytest tests/test_technical_research_facts.py tests/test_p3_research_boundary.py tests/test_p3_scorecard_research_context.py tests/test_actions_research.py tests/test_agents_offline.py tests/test_p3_research_history.py tests/api/test_research.py -q`

Expected: PASS。

Run: `python -m pytest -q`

Expected: PASS，且现有确定性评分、硬风险、归档和前端 API 测试无回归。
