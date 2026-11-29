from __future__ import annotations

from datetime import datetime, timedelta
import sqlite3
from dataclasses import replace

import pytest

from finscope.models import AgentAssessment, ResearchBrief, SourceReference
from finscope.research import (
    AttentionRating,
    FactorStatus,
    IndustryKind,
    ResearchScorecard,
    ResearchStyle,
)
from finscope.services.scorecard_research import (
    _derived_scorecard_source,
    build_scorecard_research_context,
)
from finscope.services.technical_research_facts import (
    MoneyFlowCollection,
    build_technical_research_evidence,
)
from finscope.data import DailyBar
from finscope.storage import SQLiteRepository


NOW = datetime(2026, 7, 25, 15, 0)


def _card() -> ResearchScorecard:
    return ResearchScorecard(
        ts_code="600519.SH", as_of=NOW, style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.NON_FINANCIAL, score=72,
        rating=AttentionRating.MODERATE, coverage_rate=0.6,
        factor_scores={"fundamental": 80.0, "valuation": None, "technical": 60.0, "event": None},
        factor_statuses={
            "fundamental": FactorStatus.AVAILABLE, "valuation": FactorStatus.NOT_COVERED,
            "technical": FactorStatus.AVAILABLE, "event": FactorStatus.NOT_COVERED,
        },
        factor_details={
            "fundamental": {"score": 80.0, "weight": 35.0, "status": "available", "source_ids": ("financial-1",)},
            "technical": {"score": 60.0, "weight": 20.0, "status": "available", "source_ids": ("market-1",)},
        },
        base_score=72, hard_risk_triggered=False,
        data_gaps=("估值未覆盖",), risk_not_covered=("质押",),
        source_ids=("financial-1", "market-1"), policy_version="attention-v2",
        deep_research_eligible=True,
    )


def _context(repository: SQLiteRepository):
    repository.upsert_sources([
        SourceReference(source_id="financial-1", source_type="financial", title="冻结财务证据", published_at=NOW, excerpt="旧财务摘要"),
        SourceReference(source_id="market-1", source_type="market", title="冻结行情证据", published_at=NOW, excerpt="旧行情摘要"),
    ])
    return build_scorecard_research_context(repository, _card(), "贵州茅台")


def _brief(context, *, generated_at: datetime = NOW) -> ResearchBrief:
    return ResearchBrief(
        brief_id="brief-history", event=context.event,
        assessments=[AgentAssessment(
            agent_name="technical_analyst", stance="support", summary="冻结证据支持观察",
            claims=["趋势事实"], evidence_ids=["market-1"], confidence=0.7,
        )],
        final_summary="冻结结论", risk_level="medium", evidence_completeness=1,
        action="review", generated_at=generated_at,
    )


def test_scorecard_research_archive_roundtrip_is_immutable_after_global_source_changes(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "history.sqlite3")
    context = _context(repository)

    run_id = repository.save_scorecard_research_run(
        _brief(context), context=context, model_name="deepseek-v4-pro", prompt_version="p3-v1"
    )
    repository.upsert_sources([SourceReference(
        source_id="market-1", source_type="market", title="已被全局更新的行情", published_at=NOW + timedelta(days=1), excerpt="新摘要"
    )])

    archived = repository.get_scorecard_research_run(run_id)
    assert archived.run_id == run_id
    assert archived.snapshot_state == "valid"
    assert archived.snapshot.scorecard_id == context.scorecard_id
    assert archived.snapshot.scorecard.score == 72
    assert archived.snapshot.sources_by_id["market-1"].title == "冻结行情证据"
    assert archived.snapshot.resolved_source_ids == ("financial-1", "market-1")
    assert archived.snapshot.unresolved_source_ids == ()


def test_archive_keeps_structured_generation_time_technical_snapshot_and_daily_source(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "history.sqlite3")
    repository.upsert_sources([
        SourceReference(source_id="financial-1", source_type="financial", title="冻结财务证据", published_at=NOW),
        SourceReference(source_id="market-1", source_type="market", title="冻结行情证据", published_at=NOW),
    ])
    daily_source = SourceReference(
        source_id="daily-600519-20260725", source_type="market", title="生成时日线",
        published_at=NOW, excerpt="生成时OHLCV",
    )
    evidence = build_technical_research_evidence(
        "600519.SH", [DailyBar(
            ts_code="600519.SH", traded_at=NOW, open=10, high=11, low=9, close=10,
            volume=100, source_id=daily_source.source_id,
        )], daily_sources=(daily_source,),
    )
    context = build_scorecard_research_context(repository, _card(), "贵州茅台", technical_evidence=evidence)

    run_id = repository.save_scorecard_research_run(_brief(context), context=context, model_name="model")
    archived = repository.get_scorecard_research_run(run_id)

    assert daily_source.source_id in archived.snapshot.sources_by_id
    assert '"bar_count": 1' in archived.brief.event.metadata["technical_snapshot_json"]


def test_archive_freezes_generation_time_daily_and_money_flow_evidence(tmp_path) -> None:
    """A later provider/source update must not rewrite one archived brief's facts."""

    repository = SQLiteRepository(tmp_path / "history.sqlite3")
    repository.upsert_sources([
        SourceReference(source_id="financial-1", source_type="financial", title="冻结财务证据", published_at=NOW),
        SourceReference(source_id="market-1", source_type="market", title="冻结行情证据", published_at=NOW),
    ])
    daily_source = SourceReference(
        source_id="daily-600519-20260725", source_type="market", title="生成时日线",
        published_at=NOW, excerpt="生成时OHLCV",
    )
    money_flow = MoneyFlowCollection.available(
        ts_code="600519.SH", provider="Tushare", endpoint="moneyflow", as_of=NOW,
        checked_at=NOW, unit="元", main_net_inflow=123.0, main_net_inflow_5d=456.0,
        field_semantics="净流入金额（买入额减卖出额）",
    )
    evidence = build_technical_research_evidence(
        "600519.SH", [DailyBar(
            ts_code="600519.SH", traded_at=NOW, open=10, high=11, low=9, close=10,
            volume=100, source_id=daily_source.source_id,
        )], daily_sources=(daily_source,), money_flow=money_flow,
    )
    context = build_scorecard_research_context(repository, _card(), "贵州茅台", technical_evidence=evidence)
    run_id = repository.save_scorecard_research_run(_brief(context), context=context, model_name="model")

    repository.upsert_sources([
        daily_source.model_copy(update={"excerpt": "被后续刷新覆盖的日线"}),
        money_flow.source.model_copy(update={"excerpt": "被后续刷新覆盖的资金流"}),
    ])
    archived = repository.get_scorecard_research_run(run_id)
    frozen_snapshot = archived.snapshot
    assert frozen_snapshot is not None
    assert frozen_snapshot.sources_by_id[daily_source.source_id].excerpt == "生成时OHLCV"
    assert frozen_snapshot.sources_by_id[money_flow.source.source_id].excerpt.startswith("Provider=Tushare")
    assert evidence.technical_source.source_id in frozen_snapshot.sources_by_id
    technical_json = archived.brief.event.metadata["technical_snapshot_json"]
    assert '"provider": "Tushare"' in technical_json
    assert '"main_net_inflow": 123.0' in technical_json


@pytest.mark.parametrize("invalid_kind", ("event", "assessment", "claim"))
def test_archive_rejects_missing_assessment_claim_or_event_snapshot_evidence_atomically(tmp_path, invalid_kind) -> None:
    repository = SQLiteRepository(tmp_path / "history.sqlite3")
    context = _context(repository)
    brief = _brief(context)
    if invalid_kind == "event":
        invalid = brief.model_copy(update={"event": brief.event.model_copy(update={"source_ids": ["unknown-source"]})})
    elif invalid_kind == "claim":
        invalid = brief.model_copy(update={"assessments": [AgentAssessment(
            agent_name="technical_analyst", stance="support", summary="错误证据",
            claims=["趋势事实"], claim_evidence=[{"claim": "趋势事实", "evidence_ids": ["unknown-source"]}],
            confidence=0.7,
        )]})
    else:
        invalid = brief.model_copy(update={"assessments": [AgentAssessment(
            agent_name="technical_analyst", stance="support", summary="错误证据",
            claims=["趋势事实"], evidence_ids=["unknown-source"], confidence=0.7,
        )]})

    with pytest.raises(ValueError):
        repository.save_scorecard_research_run(invalid, context=context, model_name="model")

    assert repository.list_scorecard_research_runs() == []


def test_each_same_event_archive_attempt_has_its_own_history_id_and_filters(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "history.sqlite3")
    context = _context(repository)
    first = repository.save_scorecard_research_run(_brief(context), context=context, model_name="model")
    second = repository.save_scorecard_research_run(
        _brief(context, generated_at=NOW + timedelta(seconds=1)), context=context, model_name="model"
    )

    assert first != second
    assert [item.run_id for item in repository.list_scorecard_research_runs(ts_code="600519.SH", limit=1)] == [second]
    assert [item.run_id for item in repository.list_scorecard_research_runs(limit=5)] == [second, first]


def test_legacy_null_and_malformed_archive_snapshots_are_readable_without_breaking_history(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "history.sqlite3")
    context = _context(repository)
    valid_id = repository.save_scorecard_research_run(_brief(context), context=context, model_name="model")
    legacy_id = repository.save_research_run(_brief(context), model_name="old-model")
    with repository._connection() as connection:
        connection.execute("UPDATE research_runs SET input_snapshot_json = ? WHERE run_id = ?", ("{bad-json", legacy_id))
        connection.commit()
    with repository._connection() as connection:
        connection.execute("UPDATE research_runs SET input_snapshot_json = NULL WHERE run_id = ?", (valid_id,))
        connection.commit()

    records = {item.run_id: item for item in repository.list_scorecard_research_runs()}
    assert records[valid_id].snapshot_state == "legacy_missing"
    assert records[legacy_id].snapshot_state == "invalid"


def test_existing_legacy_research_runs_table_is_migrated_with_readable_null_snapshot(tmp_path) -> None:
    seed = SQLiteRepository(tmp_path / "seed.sqlite3")
    brief = _brief(_context(seed))
    database_path = tmp_path / "legacy.sqlite3"
    connection = sqlite3.connect(database_path)
    connection.execute(
        """CREATE TABLE research_runs (
            run_id TEXT PRIMARY KEY, ts_code TEXT NOT NULL, scorecard_id TEXT,
            model_name TEXT NOT NULL, prompt_version TEXT NOT NULL,
            brief_json TEXT NOT NULL, created_at TEXT NOT NULL
        )"""
    )
    connection.execute(
        "INSERT INTO research_runs VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("legacy-run", brief.event.ts_code, None, "old", "old-prompt", brief.model_dump_json(), NOW.isoformat()),
    )
    connection.commit()
    connection.close()

    migrated = SQLiteRepository(database_path)

    assert migrated.get_scorecard_research_run("legacy-run").snapshot_state == "legacy_missing"


@pytest.mark.parametrize("case", ("same_id_mismatch", "forged_regeneration"))
def test_archive_rejects_forged_or_mismatched_derived_scorecard_source_atomically(tmp_path, case) -> None:
    repository = SQLiteRepository(tmp_path / "history.sqlite3")
    context = _context(repository)
    forged = context.scorecard_source.model_copy(update={"excerpt": "伪造的评分卡摘要"})
    if case == "same_id_mismatch":
        invalid_context = replace(context, scorecard_source=forged)
    else:
        invalid_context = replace(
            context, scorecard_source=forged, sources=(forged, *context.sources[1:])
        )

    with pytest.raises(ValueError):
        repository.save_scorecard_research_run(
            _brief(invalid_context), context=invalid_context, model_name="model"
        )

    assert repository.list_scorecard_research_runs() == []


def test_archive_rejects_unresolved_source_that_is_present_in_snapshot_atomically(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "history.sqlite3")
    context = _context(repository)
    scorecard = ResearchScorecard.model_validate_json(context.scorecard_snapshot)
    forged_source = _derived_scorecard_source(
        scorecard,
        data_gaps=context.data_gaps,
        unresolved_source_ids=("orphan-1",),
    )
    orphan = SourceReference(
        source_id="orphan-1", source_type="news", title="不应作为未解析来源保存",
        published_at=NOW,
    )
    invalid_context = replace(
        context,
        scorecard_source=forged_source,
        sources=(forged_source, *context.sources[1:], orphan),
        unresolved_source_ids=("orphan-1",),
    )

    with pytest.raises(ValueError):
        repository.save_scorecard_research_run(
            _brief(invalid_context), context=invalid_context, model_name="model"
        )

    assert repository.list_scorecard_research_runs() == []
