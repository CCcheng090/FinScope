"""Offline two-round comparison against the pre-R3 prompt serialization."""

import json
from datetime import timedelta
from pathlib import Path
from queue import Queue
from threading import BoundedSemaphore, Event, Thread, current_thread
from time import perf_counter
from types import SimpleNamespace

import pytest

from finscope.agents import llm_nodes
from finscope.data import Security
from finscope.graph.live import LiveResearchWorkflow
from finscope.graph.validation import validate_evidence_chain
from finscope.models import SourceReference
from finscope.research import AttentionRating
from finscope.research.contracts import ScorecardResearchBoundary
from finscope.research.scoring import HardRiskFlag
from finscope.services.actions import (
    ActionService, _DeadlineConnection, _EnrichmentCommitFence, _deadline_repository,
)
from finscope.services.research_telemetry import register_telemetry_sink
from finscope.storage import SQLiteRepository
from test_adversarial_debate_graph import _AdversarialClient, _event_and_sources
from test_p3_research_boundary import NOW, _event, _scorecard, _sources


with pytest.MonkeyPatch.context() as _imports:
    _imports.syspath_prepend(str(Path(__file__).parent / "api"))
    from test_dual_mode_quota import _reserved_job, cloud, offline_research


def _fixture():
    _, (tech, fin, ann) = _event_and_sources()
    days = [NOW - timedelta(days=i) for i in range(1, 100) if (NOW - timedelta(days=i)).weekday() < 5]
    bars = [
        SourceReference(
            source_id=f"tushare-daily-600519.SH-{day:%Y%m%d}", source_type="market",
            title=f"Tushare 日线行情 600519.SH · {day:%Y%m%d}", published_at=day,
            excerpt=f"开盘 101.2，最高 103.5，最低 100.2，收盘 {101+i/100:.2f}，成交量 {120000+i} 手。",
        ) for i, day in enumerate(reversed(days[:65]))
    ]
    tech = tech.model_copy(update=dict(source_id="technical-snapshot-test", published_at=NOW,
                                       excerpt=tech.excerpt + "65日窗口，资金流未覆盖。"))
    fin = fin.model_copy(update=dict(source_id="financial-1", published_at=NOW))
    ann = ann.model_copy(update=dict(source_id="announcement-1", published_at=NOW))
    derived, _, _, valuation, _, news = _sources()
    valuation = valuation.model_copy(update=dict(excerpt="PE 20，PB 2，同业分位未覆盖。"))
    news = news.model_copy(update=dict(title="订单进展", excerpt="公司 已签约。"))
    raw = [tech, *bars, fin, valuation, ann, news,
           news.model_copy(update=dict(source_id="dup", excerpt="公司  已签约。")),
           news.model_copy(update=dict(source_id="conflict", excerpt="公司 尚未签约。")),
           news.model_copy(update=dict(source_id="older", published_at=days[0])),
           news.model_copy(update=dict(source_id="notice", source_type="announcement"))]
    card = _scorecard()
    details = card.factor_details.copy()
    details["technical"] = {**details["technical"], "source_ids": tuple(b.source_id for b in bars)}
    card = card.model_copy(update=dict(
        factor_details=details, source_ids=tuple(s.source_id for s in raw),
        hard_risk_triggered=True, deep_research_eligible=False, rating=AttentionRating.AVOID,
        hard_risk_flags=(HardRiskFlag(code="test", label="冻结风险", source_id=ann.source_id),),
    ))
    event = _event()
    boundary = ScorecardResearchBoundary.create(
        scorecard=card, scorecard_id=event.event_id, resolved_source_ids=card.source_ids,
        supplemental_source_ids_by_agent={"technical_analyst": (tech.source_id,)},
        data_gaps=card.data_gaps,
    )
    event = event.model_copy(update=dict(
        source_ids=list(boundary.expected_event_source_ids()), trigger_reason="冻结评分卡复核",
        metadata={**event.metadata, "scorecard_fingerprint": boundary.fingerprint},
    ))
    return event, [derived, *raw], boundary


def _legacy_sources(state, sources, aliases, *, focus, protected_source_ids=frozenset()):
    return [dict(source_id=aliases[sid], title=s.title, published_at=s.published_at.isoformat(),
                 excerpt=s.excerpt[:2800]) for sid, s in sources.items()]


class _Replay(_AdversarialClient):
    def __init__(self, event, legacy):
        super().__init__()
        self.event = event
        self.legacy = legacy
        self.inputs = []

    def create(self, **kwargs):
        messages = kwargs["messages"]
        content = messages[-1]["content"]
        payload = json.loads(content)
        if self.legacy:
            if "role" not in payload:
                payload["event"] = self.event.model_dump(mode="json")
                for source in payload["sources"]:
                    source.pop("published_at")
            else:
                payload["event"].pop("trigger_value")
                if "upstream_claims" not in payload:
                    payload.setdefault("prior_assessments", [])
            content = json.dumps(payload, ensure_ascii=False)
            messages[-1]["content"] = content
        self.inputs.append((payload, "".join(m["content"] for m in messages)))
        return super().create(**kwargs)


def test_frozen_replay(monkeypatch):
    event, sources, boundary = _fixture()
    snapshot = boundary.compact_snapshot()
    sizes = []
    for legacy in (True, False):
        client = _Replay(event, legacy)
        events = []
        with monkeypatch.context() as patch, register_telemetry_sink(events.append):
            if legacy:
                patch.setattr(llm_nodes, "_prompt_sources", _legacy_sources)
            brief = LiveResearchWorkflow(client=client, model="offline", debate_rounds=2).invoke(
                event, sources, boundary=boundary,
            )
        validate_evidence_chain({s.source_id: s for s in sources}, brief, boundary=boundary)
        assert brief.risk_level.value == "critical" and brief.action == "review"
        assert brief.evidence_completeness == 1 and brief.debate_verdict.rounds_completed == 2
        checks = [e for e in events if e["event_type"] == "llm_validation_outcome"]
        assert len(client.inputs) == len(checks) == 8
        assert not any(e["validation_code"] == "projection_incomplete" for e in checks)
        for p, _ in client.inputs:
            visible = {alias for row in p["sources"]
                       for alias in (row["source_id"], *row.get("merged_source_ids", []))}
            assert set(p["allowed_source_ids"]) == visible
        assert all(e["passed"] and e["citation_check_passed"] for e in checks)
        assert all(p["scorecard_boundary"] == snapshot for p, _ in client.inputs)
        text = "".join(t for _, t in client.inputs)
        sizes.append((len(text), len(text.encode()) / 3))
    for label, before, after in zip(("chars", "estimated tokens (UTF-8 bytes / 3)"), *sizes):
        print(f"{label}: {before:.0f} -> {after:.0f}, saved {1-after/before:.2%}")
        assert after <= before * .8
    for p, _ in client.inputs:
        assert "source_ids" not in p["event"]
        if p.get("role") == "news_event_analyst":
            rows = [s for s in p["sources"] if s["title"] == "订单进展"]
            assert len(rows) == 4 and sum(len(r.get("merged_source_ids", [])) for r in rows) == 1
            assert {r["excerpt"] for r in rows} == {"公司 已签约。", "公司 尚未签约。"}
        if p.get("role") == "technical_analyst":
            assert len(p["sources"]) == 7 and "daily_anchors" in p["sources"][0]


def test_projection_keeps_middle_citations_and_unaggregated_series():
    event, sources, _ = _fixture()
    packet, *bars = sources[1:67]
    cited = bars[19].model_copy(update={"excerpt": "引用原文" * 800})
    bars[19] = cited
    claim = SimpleNamespace(evidence_ids=[cited.source_id])
    upstream = SimpleNamespace(agent_name="bull_researcher", claim_evidence=[claim])
    state = dict(event=event, assessments=[upstream])
    background = sources[-1].model_copy(update={"title": "背景", "excerpt": "背景" * 500})

    def project(items):
        scoped = {s.source_id: s for s in items}
        _, aliases = llm_nodes._source_aliases(scoped)
        return llm_nodes._prompt_sources(state, scoped, aliases, focus=True)

    assert len(project(bars)) == 65
    assert len(project([packet, *bars[:5]])) == 6
    rows = project([packet, *bars, background])
    assert [row["source_id"] for row in rows] == ["S1", "S2", "S21", "S62", "S63", "S64", "S65", "S66", "S67"]
    assert rows[2]["excerpt"] == cited.excerpt
    assert len(rows[-1]["excerpt"]) < len(background.excerpt)


def test_shared_deadline(tmp_path, monkeypatch):
    repo = SQLiteRepository(tmp_path / "test.db")
    repo.upsert_securities([Security(ts_code=_event().ts_code, name=_event().name)])
    service = ActionService(repo, SimpleNamespace(auth_required=False))
    service.enrichment_budget_seconds = budget = .15
    release, finished = Event(), Queue()
    source = _sources()[1]

    def slow(self, *args, **kwargs):
        try:
            release.wait(3)
            self.repository.upsert_sources([source])
        finally:
            finished.put(True)

    for method in ("daily", "financial", "market_facts", "soft_risk_facts"):
        monkeypatch.setattr(ActionService, "_refresh_" + method, slow)
    events = []
    with register_telemetry_sink(events.append):
        start = perf_counter()
        service._enrich_stock_before_research(_event())
        duration = perf_counter() - start
    frozen = repo.get_sources_map([source.source_id])
    release.set()
    for _ in range(4):
        finished.get(timeout=2)
    assert frozen == repo.get_sources_map([source.source_id]) == {}
    assert budget <= duration < 2.5 * budget
    domains = events[-1]["domains"]
    assert len(domains) == 4
    assert all(d["timed_out"] and not d["ok"] and d["duration_ms"] > 0 for d in domains.values())


def test_transaction_open_before_expiry_rolls_back(tmp_path, monkeypatch):
    repo = SQLiteRepository(tmp_path / "commit.db")
    clock = iter([1.0, 3.0])
    monkeypatch.setattr("finscope.services.actions.perf_counter", lambda: next(clock))
    scoped = _deadline_repository(repo, _EnrichmentCommitFence(2.0))
    source = _sources()[1]
    with pytest.raises(TimeoutError):
        scoped.upsert_sources([source])
    assert repo.get_sources_map([source.source_id]) == {}


def test_close_waits_for_admitted_commit_and_rejects_next():
    fence = _EnrichmentCommitFence(perf_counter() + 5)
    entered, release, closing, closed = Event(), Event(), Event(), Event()
    operations = []

    def commit():
        entered.set()
        release.wait(2)
        operations.append("commit")

    def close():
        closing.set()
        fence.close()
        operations.append("closed")
        closed.set()

    conn = _DeadlineConnection(SimpleNamespace(
        commit=commit, rollback=lambda: operations.append("rollback"),
    ), fence)
    writer = Thread(target=conn.commit)
    closer = Thread(target=close)
    writer.start()
    assert entered.wait(1)
    closer.start()
    try:
        assert closing.wait(1) and not closed.wait(.05)
    finally:
        release.set()
        writer.join(2)
        closer.join(2)
    assert fence.closed and fence.committed_any
    with pytest.raises(TimeoutError):
        conn.commit()
    assert operations == ["commit", "closed", "rollback"]


def test_partial_commit_recalculates_after_closure(tmp_path, monkeypatch):
    repo = SQLiteRepository(tmp_path / "partial.db")
    repo.upsert_securities([Security(ts_code=_event().ts_code, name=_event().name)])
    service = ActionService(repo, SimpleNamespace(auth_required=False))
    service.enrichment_budget_seconds = .2
    first, late = _sources()[1:3]
    release, finished = Event(), Event()
    fences, recalculated = [], []

    def refresh(self, *args, **kwargs):
        fences.append(self._enrichment_fence)
        self.repository.upsert_sources([first])
        try:
            release.wait(3)
            self.repository.upsert_sources([late])
        finally:
            finished.set()

    def recalc(entry):
        recalculated.append((fences[0].closed, repo.get_sources_map([first.source_id, late.source_id])))

    def fail(*args, **kwargs):
        raise RuntimeError("unavailable")

    monkeypatch.setattr(ActionService, "_refresh_daily", refresh)
    for method in ("financial", "market_facts", "soft_risk_facts"):
        monkeypatch.setattr(ActionService, "_refresh_" + method, fail)
    monkeypatch.setattr(service, "_recalculate_refreshed_scorecard", recalc)
    monkeypatch.setattr(service, "_sync_single_screener_row", lambda entry: None)
    events = []
    try:
        with register_telemetry_sink(events.append):
            service._enrich_stock_before_research(_event())
    finally:
        release.set()
    assert finished.wait(2)
    assert events[-1]["domains"]["daily"]["timed_out"]
    assert recalculated == [(True, {first.source_id: first})]
    assert repo.get_sources_map([late.source_id]) == {}


def test_blocked_providers_hold_bounded_daemon_slots(tmp_path, monkeypatch):
    repo = SQLiteRepository(tmp_path / "bounded.db")
    service = ActionService(repo, SimpleNamespace(auth_required=False))
    service.enrichment_budget_seconds = .1
    slots = BoundedSemaphore(2)
    monkeypatch.setattr("finscope.services.actions._ENRICHMENT_SLOTS", slots)
    release, workers = Event(), []

    def block(*args, **kwargs):
        workers.append(current_thread())
        release.wait(3)

    for method in ("daily", "financial", "market_facts", "soft_risk_facts"):
        monkeypatch.setattr(ActionService, "_refresh_" + method, block)
    try:
        for _ in range(4):
            service._enrich_stock_before_research(_event())
        assert len(workers) == 2 and all(w.daemon and w.is_alive() for w in workers)
    finally:
        release.set()
        for worker in workers:
            worker.join(2)
    assert slots.acquire(False) and slots.acquire(False)


@pytest.mark.parametrize("category", [
    "llm_connection_failed", "llm_rate_limited", "token_truncated", "json_invalid",
    "schema_invalid", "source_reference_invalid", "claim_reference_invalid", "narrative_invalid",
])
def test_classified_attempts(category):
    def create(**kwargs):
        if category == "llm_connection_failed":
            raise ConnectionError()
        if category == "llm_rate_limited":
            raise RuntimeError("rate limit")
        finding = dict(claim="事实", evidence_ids=["S1"])
        if category == "source_reference_invalid":
            finding["evidence_ids"] = ["S999"]
        if category == "claim_reference_invalid":
            finding["upstream_claim_ids"] = ["C999"]
        summary = "建议立即买入" if category == "narrative_invalid" else "摘要"
        content = json.dumps(dict(summary=summary, findings=[finding]))
        if category == "schema_invalid":
            content = "{}"
        if category in ("json_invalid", "token_truncated"):
            content = "{"
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content),
            finish_reason="length" if category == "token_truncated" else "stop")])

    event, sources = _event_and_sources()
    events = []

    def request():
        return llm_nodes.request_llm_assessment(
            client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create))),
            model="offline", agent_name="technical_analyst", stance="neutral",
            state=dict(event=event, sources={s.source_id: s for s in sources}, assessments=[]),
        )
    with register_telemetry_sink(events.append):
        if category.startswith("llm_"):
            with pytest.raises(llm_nodes.LLMRequestError):
                request()
            assert [e["error_category"] for e in events] == [category]
        else:
            result = request()
            assert not result.claims and not result.evidence_ids and result.confidence == 0
            assert [e["attempt"] for e in events if e["event_type"] == "llm_call_completed"] == [1, 2]
            assert [e["error_category"] for e in events if e["event_type"] == "llm_validation_outcome"] == [category] * 2

@pytest.mark.parametrize("mode", ["direct", "worker_timeout", "projection_failure"])
def test_committed_enrichment_generation(offline_research, monkeypatch, mode):
    from unittest.mock import Mock
    from finscope.workers.tasks import execute_research_job

    env = offline_research
    service = env.service
    monkeypatch.delattr(service, "_enrich_stock_before_research")
    monkeypatch.setattr(env.repo, "get_daily_bars", lambda *a, **kw: [])
    first = _sources()[1]

    def refresh(self, *args, **kwargs):
        self.repository.upsert_sources([first])
        if mode == "worker_timeout":
            raise TimeoutError

    def unavailable(*args, **kwargs):
        raise RuntimeError("offline")

    monkeypatch.setattr(ActionService, "_refresh_daily", refresh)
    for method in ("financial", "market_facts", "soft_risk_facts"):
        monkeypatch.setattr(ActionService, "_refresh_" + method, unavailable)
    recalc = Mock(side_effect=None if mode == "projection_failure" else unavailable)
    sync = Mock(side_effect=unavailable)
    monkeypatch.setattr(service, "_recalculate_refreshed_scorecard", recalc)
    monkeypatch.setattr(service, "_sync_single_screener_row", sync)
    events = []
    with register_telemetry_sink(events.append):
        if mode == "worker_timeout":
            params = _reserved_job(env)
            params["action_service"] = None
            monkeypatch.setattr("finscope.workers.tasks.ActionService", lambda *a, **kw: service)
            result = execute_research_job(**params)
            assert result["status"] == "failed"
            assert result["error_code"] == "scorecard_recalculation_failed"
            assert env.repo.get_research_job("atomic").quota_state == "refunded"
            assert env.repo.get_user_by_id(env.uid).brief_quota_used == 0
        else:
            outcome = service.generate_research(env.code, enrich_if_needed=True)
            if mode == "projection_failure":
                assert outcome.status == "succeeded", outcome
                sync.assert_called_once()
                env.workflow.invoke.assert_called_once()
            else:
                assert outcome.status == "failed"
                assert outcome.error_code == "scorecard_recalculation_failed"
    recalc.assert_called_once()
    assert env.repo.get_sources_map([first.source_id]) == {first.source_id: first}
    summary, = [e for e in events if e["event_type"] == "enrichment_summary"]
    assert summary["domains"]["daily"]["timed_out"] == (mode == "worker_timeout")
    if mode != "projection_failure":
        env.workflow.invoke.assert_not_called()
        sync.assert_not_called()


@pytest.mark.parametrize("count", [7, 12, 32, 65])
@pytest.mark.parametrize("domain_count", [1, 2, 3])
def test_all_allowed_domains_restore_their_sources(count, domain_count):
    from finscope.models import AgentAssessment, ClaimEvidence

    event, raw, _ = _fixture()
    packet, *bars = raw[1:67]
    bars = bars[:count]
    middle = bars[1] = bars[1].model_copy(update={"excerpt": "中间日线" * 1000})
    news, duplicate, conflict = raw[-5:-2]
    sources = {s.source_id: s for s in [packet, *bars, news, duplicate, conflict]}
    state = dict(event=event, sources=sources, assessments=[])
    for i, role in enumerate(("technical_analyst", "fundamental_analyst", "news_event_analyst")[:domain_count]):
        ids = [middle.source_id, (duplicate, conflict, news)[i].source_id]
        claim = ClaimEvidence(claim_id=f"domain-{i}", claim=role, evidence_ids=ids)
        state["assessments"].append(AgentAssessment(
            agent_name=role, summary=role, claims=[role], stance="neutral",
            claim_evidence=[claim], evidence_ids=ids, confidence=.5,
        ))
    refs = llm_nodes._freeze_references(state, "bear_researcher", 1, "opening", None)
    payload = json.loads(refs.payload_json)
    assert not refs.excluded and "projection_gaps" not in payload
    assert len(payload["allowed_domain_claim_ids"]) == domain_count
    assert not payload["allowed_target_claim_ids"]
    visible = {alias: row for row in payload["sources"]
               for alias in (row["source_id"], *row.get("merged_source_ids", []))}
    assert set(payload["allowed_source_ids"]) == set(visible)
    assert sum(len(row.get("merged_source_ids", [])) for row in payload["sources"]) == 1
    assert len([row for row in payload["sources"] if row["title"] == "订单进展"]) == 2
    for projected, node in zip(payload["upstream_claims"], state["assessments"], strict=True):
        assert projected["claim_id"] in payload["allowed_domain_claim_ids"]
        assert [refs.sources[s] for s in projected["evidence_ids"]] == node.evidence_ids
        for alias in projected["evidence_ids"]:
            assert " ".join(visible[alias]["excerpt"].split()) == " ".join(sources[refs.sources[alias]].excerpt.split())
    assert visible["S3"]["excerpt"] == middle.excerpt
    if count >= 12:
        assert "S4" in refs.hidden and "S4" not in visible
    with pytest.raises(TypeError):
        refs.sources["S1"] = "other"
