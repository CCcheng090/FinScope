# Domain Agent Claim Lineage Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ensure every new Bull/Bear research claim is traceable through technical, fundamental, or news Agent conclusions to frozen source evidence.

**Architecture:** Extend the existing JSON domain contract instead of adding database columns. Domain Agents emit stable per-run claim IDs, Bull/Bear emit upstream claim references, graph validation rejects broken lineage, and the existing immutable `brief_json` archive preserves the complete chain. React receives the additive fields and renders a read-only Chinese lineage view.

**Tech Stack:** Python 3.11+, Pydantic 2, LangGraph, FastAPI, SQLite JSON archives, pytest, React 18, TypeScript, Ant Design, Vitest.

---

### Task 1: Add Backward-Compatible Claim Lineage Contracts

**Files:**
- Modify: `src/finscope/models.py`
- Test: `tests/test_claim_lineage_contracts.py`

- [ ] **Step 1: Write failing model tests**

Add tests that require `ClaimEvidence` to accept `claim_id` and `upstream_claim_ids`, reject duplicate or self-referencing upstream IDs, and still parse legacy objects containing only `claim` and `evidence_ids`.

```python
def test_claim_evidence_keeps_legacy_archives_compatible():
    item = ClaimEvidence(claim="旧结论", evidence_ids=["S1"])
    assert item.claim_id is None
    assert item.upstream_claim_ids == []

def test_claim_evidence_rejects_self_reference():
    with pytest.raises(ValidationError):
        ClaimEvidence(
            claim_id="technical-1", claim="技术结论", evidence_ids=["S1"],
            upstream_claim_ids=["technical-1"],
        )
```

- [ ] **Step 2: Verify RED**

Run: `python -m pytest tests/test_claim_lineage_contracts.py -q`

Expected: FAIL because the lineage fields do not exist.

- [ ] **Step 3: Implement the additive contract**

Add optional identifiers without changing legacy JSON parsing:

```python
class ClaimEvidence(BaseModel):
    claim_id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_-]{2,63}$")
    claim: str = Field(min_length=1)
    evidence_ids: list[str] = Field(default_factory=list)
    upstream_claim_ids: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_lineage_ids(self) -> "ClaimEvidence":
        if len(self.upstream_claim_ids) != len(set(self.upstream_claim_ids)):
            raise ValueError("upstream_claim_ids must be unique")
        if self.claim_id and self.claim_id in self.upstream_claim_ids:
            raise ValueError("claim cannot reference itself")
        return self
```

- [ ] **Step 4: Verify GREEN and legacy tests**

Run: `python -m pytest tests/test_claim_lineage_contracts.py tests/test_research_storage.py tests/test_p3_research_history.py -q`

Expected: all selected tests PASS.

### Task 2: Make Domain/Bull/Bear LLM Inputs and Outputs Explicit

**Files:**
- Modify: `src/finscope/agents/llm_nodes.py`
- Test: `tests/test_llm_claim_lineage.py`
- Test: `tests/test_llm_nodes.py`

- [ ] **Step 1: Write failing prompt and remapping tests**

Test that domain findings receive deterministic IDs after alias remapping, Bull input contains only the three domain Agent claim projections, and Bear input contains both Bull and domain projections. Test that unknown upstream aliases enter the existing two-attempt safe-degrade path.

```python
def test_bull_receives_domain_claims_and_returns_upstream_lineage():
    state = state_with_domain_assessments()
    assessment = request_llm_assessment(
        client=fake_client({
            "summary": "正向论据",
            "findings": [{
                "claim": "趋势与盈利证据共同支持继续研究",
                "evidence_ids": ["S1", "S2"],
                "upstream_claim_ids": ["C1", "C2"],
            }],
            "data_gaps": [], "uncertainties": [], "confidence": 0.7,
        }),
        state=state, agent_name="bull_researcher", stance="support",
        model="test",
    )
    assert assessment.claim_evidence[0].upstream_claim_ids == [
        "technical-1", "fundamental-1",
    ]
```

- [ ] **Step 2: Verify RED**

Run: `python -m pytest tests/test_llm_claim_lineage.py -q`

Expected: FAIL because claim aliases and lineage fields are not exposed.

- [ ] **Step 3: Implement role-scoped prior claim projections**

Add helpers that assign short prompt aliases (`C1`, `C2`) to existing claim IDs and expose only the correct upstream Agents. Extend `_AssessmentPayload.findings` to accept the new fields. After source alias remapping, assign deterministic domain IDs such as `technical-1`, `fundamental-1`, `news-1`, `bull-1`, and `bear-1`; remap `upstream_claim_ids` from prompt aliases to stored IDs.

The Bull system instruction must require at least one upstream domain claim per finding. The Bear instruction must require at least one Bull claim plus a domain claim inherited by that Bull claim. If no eligible upstream conclusion exists, `findings=[]` and `data_gaps` must explain the limitation.

- [ ] **Step 4: Verify GREEN and existing structured-output behavior**

Run: `python -m pytest tests/test_llm_claim_lineage.py tests/test_llm_nodes.py -q`

Expected: all selected tests PASS, including repair and safe-degrade cases.

### Task 3: Enforce the Complete Lineage at the Graph Boundary

**Files:**
- Modify: `src/finscope/graph/validation.py`
- Modify: `src/finscope/agents/nodes.py`
- Modify: `src/finscope/graph/live.py`
- Test: `tests/test_claim_lineage_validation.py`
- Test: `tests/test_langgraph_live.py`

- [ ] **Step 1: Write failing graph validation tests**

Cover duplicate claim IDs, unknown upstream IDs, Bull without a domain parent, Bear without both Bull and domain ancestry, and a valid complete chain.

```python
def test_bear_requires_bull_and_domain_ancestry():
    brief = brief_with_lineage(
        domain_claim="technical-1",
        bull_upstream=["technical-1"],
        bear_upstream=["bull-1"],
    )
    with pytest.raises(ValueError, match="Bear.*domain"):
        validate_evidence_chain(SOURCES, brief)
```

- [ ] **Step 2: Verify RED**

Run: `python -m pytest tests/test_claim_lineage_validation.py -q`

Expected: FAIL because `validate_evidence_chain` currently validates source IDs only.

- [ ] **Step 3: Implement `validate_claim_lineage`**

Build a claim registry from all assessments, require unique IDs for new domain/Bull/Bear claims, and validate role rules. Preserve legacy briefs by skipping lineage enforcement only when every claim has `claim_id=None`; mixed new/legacy lineage in a newly generated brief must fail. Call this function from `validate_evidence_chain` before a successful live brief is returned and archived.

Update `evidence_audit_node` to include lineage failures in audit uncertainty and prevent a positive completeness claim for an unsupported Bull/Bear statement. Do not change deterministic score, rating, coverage, penalties, or hard-risk state.

- [ ] **Step 4: Verify GREEN and live workflow compatibility**

Run: `python -m pytest tests/test_claim_lineage_validation.py tests/test_langgraph_live.py tests/test_p3_research_boundary.py -q`

Expected: all selected tests PASS.

### Task 4: Verify Immutable Archive and API Serialization

**Files:**
- Modify only if required: `src/finscope/services/read_models.py`
- Test: `tests/test_claim_lineage_storage.py`
- Test: `tests/api/test_research.py`

- [ ] **Step 1: Write failing round-trip and immutability tests**

Save a new research run containing domain/Bull/Bear lineage, reload it through `SQLiteRepository`, then retrieve it via FastAPI. Assert the IDs survive exactly. Save a later source and a second run, then assert the first run JSON is byte-for-byte semantically unchanged.

```python
assert loaded.brief.assessments[1].claim_evidence[0].upstream_claim_ids == ["technical-1"]
assert api_detail["brief"]["assessments"][1]["claim_evidence"][0]["claim_id"] == "bull-1"
assert first_before.brief.model_dump(mode="json") == first_after.brief.model_dump(mode="json")
```

- [ ] **Step 2: Verify RED**

Run: `python -m pytest tests/test_claim_lineage_storage.py tests/api/test_research.py -q`

Expected: new assertions FAIL until the additive fields pass through the archive/API boundary.

- [ ] **Step 3: Make only required serialization changes**

The existing `ResearchBrief.model_dump_json()` and dict API DTO should preserve additive fields automatically. Modify `read_models.py` only if it currently projects them away. Do not migrate or update old rows; legacy records keep `claim_id=None` and display the legacy lineage state.

- [ ] **Step 4: Verify GREEN**

Run: `python -m pytest tests/test_claim_lineage_storage.py tests/api/test_research.py tests/test_p3_research_history.py -q`

Expected: all selected tests PASS and the old archive fixture remains unchanged.

### Task 5: Render Read-Only Chinese Lineage in React

**Files:**
- Modify: `web/src/types/api.ts`
- Create: `web/src/features/research/claimLineage.ts`
- Create: `web/src/components/research/ClaimLineage.tsx`
- Modify: `web/src/features/research/ArchivePage.tsx`
- Test: `web/src/features/research/claimLineage.test.ts`
- Test: `web/src/features/research/ArchivePage.test.tsx`

- [ ] **Step 1: Write failing view-model and UI tests**

Require additive TypeScript fields and a view model that resolves Bull/Bear claim parents to Chinese Agent names. Verify a legacy brief displays “该历史简报未保存领域结论引用链” and does not fabricate parents.

```typescript
expect(buildClaimLineage(assessments).get('bear-1')?.parents.map((item) => item.claimId))
  .toEqual(['bull-1', 'technical-1'])
expect(screen.getByText('该历史简报未保存领域结论引用链')).toBeVisible()
```

- [ ] **Step 2: Verify RED**

Run: `npm test -- --run src/features/research/claimLineage.test.ts src/features/research/ArchivePage.test.tsx`

Expected: FAIL because the view model and component do not exist.

- [ ] **Step 3: Implement the read-only lineage component**

Extend `Assessment` with `claim_evidence`, where each item has `claim_id`, `claim`, `evidence_ids`, and `upstream_claim_ids`. Build a pure resolver that never requests data. Render each Bull/Bear finding with short tags such as “依据：技术结论 1 / 基本面结论 1” and an expandable detail showing the upstream conclusion and source count. Keep raw long source IDs in the existing evidence audit drawer, not ordinary brief text.

- [ ] **Step 4: Verify GREEN and production build**

Run: `npm test -- --run src/features/research/claimLineage.test.ts src/features/research/ArchivePage.test.tsx`

Expected: all selected tests PASS.

Run: `npm run build`

Expected: TypeScript and Vite production build exit successfully.

### Task 6: End-to-End Regression and Acceptance

**Files:**
- No production changes unless a failing acceptance test reveals a scoped defect.

- [ ] **Step 1: Run backend lineage and full regression suites**

Run: `python -m pytest -q`

Expected: all backend tests PASS.

- [ ] **Step 2: Run frontend full regression suite**

Run: `npm test -- --run --reporter=dot`

Expected: all frontend tests PASS.

- [ ] **Step 3: Verify production build and behavior checklist**

Run: `npm run build`

Expected: build exits successfully.

Acceptance checklist:

- A new domain source enters only its allowed specialist Agent prompt.
- Each new domain claim resolves to frozen source evidence.
- Each Bull claim resolves to one or more domain claims.
- Each Bear claim resolves to a Bull claim and domain ancestry.
- Unknown lineage safely degrades instead of being archived as trustworthy.
- Opening an old or new archive performs no Provider or LLM request.
- Old archives remain readable and are never backfilled.

## Workspace Note

`D:\Codexproject\mini项目` is not currently a Git repository, so the commit steps normally required by this workflow cannot be performed. Test checkpoints and file-level reviews will be used between tasks; no Git initialization will be performed without explicit authorization.
