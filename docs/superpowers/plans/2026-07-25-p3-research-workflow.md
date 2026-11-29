# P3 Research Workflow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` task-by-task. Each implementation task must be reviewed for specification compliance and code quality before the next dependent task.

**Goal:** Make an explicitly requested scorecard research run a durable, source-audited TradingAgents-Lite brief, while keeping all deterministic score and risk decisions immutable.

**Architecture:** A scorecard-to-research context builder will construct the event, deterministic source snapshot, and resolvable cached evidence without network access. The LangGraph workflow will receive a typed deterministic boundary and role-scoped evidence instructions; its output remains explanatory only. A successful run is persisted with the exact scorecard identity, model/prompt version, source snapshot and final brief, and can be read back by the report UI. Any missing source, output-contract failure, or LLM request failure leaves prior runs and scorecards unchanged.

**Tech Stack:** Python 3.11+, Pydantic, LangGraph, OpenAI-compatible DeepSeek client, SQLite, Streamlit, pytest.

---

### Task 1: Scorecard research-context builder

**Files:**
- Create: `src/finscope/services/scorecard_research.py`
- Modify: `src/finscope/services/__init__.py`
- Modify: `app.py`
- Test: `tests/test_p3_scorecard_research_context.py`

- [ ] Write tests proving the builder: converts one persisted scorecard into a synthetic research event; includes a deterministic scorecard source with score, rating, coverage, factor states, gaps, penalty and hard-risk status; resolves only known cached source IDs; and treats missing historical IDs as explicit gaps rather than inventing evidence.
- [ ] Run the new tests and observe failure because the builder does not exist.
- [ ] Implement the builder without LLM/network calls. Its returned context must carry the scorecard identity and a source snapshot; it must not mutate the repository.
- [ ] Replace the `app.py` inline scorecard-event/source assembly with the builder, retaining the explicit "生成研究简报" button as the only LLM entry point.
- [ ] Run context, app smoke and scorecard tests.

### Task 2: Deterministic-boundary and specialist-evidence contract

**Files:**
- Modify: `src/finscope/graph/state.py`
- Modify: `src/finscope/graph/live.py`
- Modify: `src/finscope/agents/llm_nodes.py`
- Modify: `src/finscope/graph/validation.py`
- Test: `tests/test_p3_research_boundary.py`

- [ ] Write tests proving that every LLM request contains the immutable score/rating/coverage/risk boundary, exposes factor data gaps, and scopes the technical/fundamental/news specialists to their assigned evidence domain.
- [ ] Run the tests and observe failure against the untyped current workflow state.
- [ ] Add a typed deterministic research-boundary object to graph state. Agents may explain it but cannot return a replacement score, rating, coverage, risk penalty or hard-risk decision.
- [ ] Validate that final generated assessments can only cite sources in the frozen snapshot and that a generated brief cannot contain an unknown/changed deterministic boundary.
- [ ] Run LangGraph and LLM-node regression tests.

### Task 3: Persistent research-run audit trail and report retrieval

**Files:**
- Modify: `src/finscope/storage/sqlite.py`
- Modify: `src/finscope/models.py` only if a backwards-compatible run view model is needed
- Modify: `app.py`
- Modify: `src/finscope/ui/views.py`
- Test: `tests/test_p3_research_run_storage.py`
- Test: `tests/test_p3_report_ui.py`

- [ ] Write tests proving a successful run persists the exact scorecard ID, model, prompt version, immutable boundary/source snapshot and brief; source IDs must resolve before persistence; historic runs can be listed without calling an LLM or data provider.
- [ ] Run the tests and observe failure because current storage writes no scorecard link/snapshot and offers no read API.
- [ ] Add a backwards-compatible storage read model/API and persist the requested audit metadata. Existing `research_runs` rows remain readable.
- [ ] Render saved scorecard research briefs in the report page with deterministic rating/risk context and sources, without remote calls on refresh.
- [ ] Run storage/UI regression tests.

### Task 4: Failure boundaries and end-to-end acceptance

**Files:**
- Modify: focused implementation files only when a failing acceptance test identifies a root cause
- Test: `tests/test_p3_research_end_to_end.py`

- [ ] Write end-to-end tests for: explicit user run succeeds with a fake structured client; malformed output safely degrades or fails without overwriting an old run; unknown cached evidence blocks persistence; pages/scan paths do not call the LLM; and low-score/coverage cards remain researchable but retain their deterministic WATCH/AVOID boundary.
- [ ] Run the tests and verify red states where new behavior is missing.
- [ ] Implement the smallest fixes required by the failures.
- [ ] Run all P3 tests, then `python -m pytest -q`, `python -m compileall -q src app.py tests`, and `python -m pip check`.
- [ ] Perform one explicit DeepSeek smoke run only after unit/integration tests pass; do not log credentials or model chain-of-thought. If the live provider is unavailable, report that external blocker separately and keep deterministic test acceptance complete.
