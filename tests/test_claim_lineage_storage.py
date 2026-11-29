from __future__ import annotations

from datetime import datetime, timedelta
import sqlite3

from finscope.models import AgentAssessment, ClaimEvidence, ResearchBrief, SourceReference
from finscope.research import AttentionRating, IndustryKind, ResearchScorecard, ResearchStyle
from finscope.services.scorecard_research import build_scorecard_research_context
from finscope.storage import SQLiteRepository


NOW = datetime(2026, 7, 27, 9, 0)


def _scorecard() -> ResearchScorecard:
    return ResearchScorecard(
        ts_code="600519.SH", as_of=NOW, style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.UNKNOWN, score=50, rating=AttentionRating.WATCH,
        coverage_rate=0.2,
        factor_scores={"fundamental": None, "valuation": None, "technical": 50, "event": None},
        hard_risk_triggered=False, data_gaps=("行业未覆盖",), risk_not_covered=("质押",),
        source_ids=("market-1",), policy_version="attention-v2", deep_research_eligible=False,
    )


def _brief(context, *, generated_at: datetime = NOW) -> ResearchBrief:
    findings = (
        ("technical_analyst", "neutral", "领域结论", "technical-1", []),
        ("bull_researcher", "support", "Bull 结论", "bull-1", ["technical-1"]),
        ("bear_researcher", "risk", "Bear 结论", "bear-1", ["bull-1", "technical-1"]),
    )
    return ResearchBrief(
        brief_id=f"brief-{generated_at:%H%M%S}", event=context.event,
        assessments=[AgentAssessment(
            agent_name=agent_name, stance=stance, summary=claim, claims=[claim],
            claim_evidence=[ClaimEvidence(
                claim_id=claim_id, claim=claim, evidence_ids=["market-1"],
                upstream_claim_ids=upstream_claim_ids,
            )],
            evidence_ids=["market-1"], confidence=0.7,
        ) for agent_name, stance, claim, claim_id, upstream_claim_ids in findings],
        final_summary="冻结结论", risk_level="medium", evidence_completeness=1,
        action="review", generated_at=generated_at,
    )


def _source(*, title: str, published_at: datetime) -> SourceReference:
    return SourceReference(
        source_id="market-1", source_type="market", title=title,
        published_at=published_at, excerpt=title,
    )


def _raw_archive(database_path, run_id: str) -> tuple[str, str]:
    with sqlite3.connect(database_path) as connection:
        row = connection.execute(
            "SELECT brief_json, input_snapshot_json FROM research_runs WHERE run_id = ?",
            (run_id,),
        ).fetchone()
    assert row is not None
    return row


def test_claim_lineage_roundtrips_and_first_archive_stays_frozen_after_new_source_and_run(tmp_path) -> None:
    database_path = tmp_path / "claim-lineage.sqlite3"
    repository = SQLiteRepository(database_path)
    repository.upsert_sources([_source(title="冻结行情", published_at=NOW)])
    first_context = build_scorecard_research_context(repository, _scorecard(), "贵州茅台")
    first_run_id = repository.save_scorecard_research_run(
        _brief(first_context), context=first_context, model_name="test-model", prompt_version="lineage-v1",
    )
    frozen_json = _raw_archive(database_path, first_run_id)

    archived = repository.get_scorecard_research_run(first_run_id)
    lineage = [item.claim_evidence[0] for item in archived.brief.assessments]
    assert [(item.claim_id, item.upstream_claim_ids, item.evidence_ids) for item in lineage] == [
        ("technical-1", [], ["market-1"]),
        ("bull-1", ["technical-1"], ["market-1"]),
        ("bear-1", ["bull-1", "technical-1"], ["market-1"]),
    ]

    repository.upsert_sources([_source(title="新行情", published_at=NOW + timedelta(days=1))])
    second_context = build_scorecard_research_context(repository, _scorecard(), "贵州茅台")
    repository.save_scorecard_research_run(
        _brief(second_context, generated_at=NOW + timedelta(seconds=1)),
        context=second_context, model_name="test-model", prompt_version="lineage-v2",
    )

    assert _raw_archive(database_path, first_run_id) == frozen_json
    reloaded = repository.get_scorecard_research_run(first_run_id)
    assert reloaded.snapshot is not None
    assert reloaded.snapshot.sources_by_id["market-1"].title == "冻结行情"
