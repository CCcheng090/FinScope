from __future__ import annotations

import json
from datetime import datetime

import pytest

from finscope.models import SourceReference
from finscope.research import (
    AttentionRating,
    FactorStatus,
    HardRiskFlag,
    IndustryKind,
    ResearchScorecard,
    ResearchStyle,
)
from finscope.services.scorecard_research import build_scorecard_research_context
from finscope.services.technical_research_facts import (
    TechnicalResearchEvidence,
    build_technical_snapshot,
)
from finscope.storage import SQLiteRepository


NOW = datetime(2026, 7, 25, 15, 0)


def make_card(
    *,
    source_ids: tuple[str, ...] = ("financial-1", "missing-1"),
    style: ResearchStyle = ResearchStyle.BALANCED,
) -> ResearchScorecard:
    return ResearchScorecard(
        ts_code="600519.SH",
        as_of=NOW,
        style=style,
        industry_kind=IndustryKind.NON_FINANCIAL,
        score=72,
        rating=AttentionRating.MODERATE,
        coverage_rate=0.6,
        factor_scores={"fundamental": 80.0, "valuation": None, "technical": 60.0, "event": None},
        factor_statuses={
            "fundamental": FactorStatus.AVAILABLE,
            "valuation": FactorStatus.NOT_COVERED,
            "technical": FactorStatus.AVAILABLE,
            "event": FactorStatus.NOT_COVERED,
        },
        factor_details={
            "fundamental": {"score": 80.0, "weight": 35.0, "status": "available", "source_ids": ("financial-1",)},
            "valuation": {"score": None, "weight": 20.0, "status": "not_covered", "source_ids": ()},
        },
        base_score=72,
        risk_penalty=0,
        risk_penalty_source_ids=(),
        hard_risk_triggered=False,
        data_gaps=("估值缺少可验证的行业/历史分位",),
        risk_not_covered=("质押", "减持"),
        source_ids=source_ids,
        policy_version="attention-v2",
        deep_research_eligible=True,
    )


def test_context_creates_truthful_scorecard_source_and_resolves_only_known_sources(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "research.sqlite3")
    repository.upsert_sources([
        SourceReference(
            source_id="financial-1", source_type="financial", title="财务来源", published_at=NOW,
            excerpt="可验证财务事实",
        )
    ])

    context = build_scorecard_research_context(repository, make_card(), "贵州茅台")

    assert context.scorecard_id == "scorecard-600519.SH-20260725150000-balanced"
    assert context.event.name == "贵州茅台"
    assert context.event.source_ids == ["derived-scorecard-600519.SH-20260725150000-balanced", "financial-1"]
    assert [item.source_id for item in context.sources] == context.event.source_ids
    assert context.resolved_source_ids == ("financial-1",)
    assert context.unresolved_source_ids == ("missing-1",)
    assert context.data_gaps[-1] == "研究上下文未找到评分卡来源：missing-1"
    assert "研究上下文未找到评分卡来源：missing-1" in context.scorecard_source.excerpt
    assert "关注分 72" in context.scorecard_source.excerpt
    assert "评级 moderate_attention" in context.scorecard_source.excerpt
    assert "数据覆盖率 60%" in context.scorecard_source.excerpt
    assert "fundamental：状态 available，分数 80，来源 financial-1，权重 35，贡献 未记录" in context.scorecard_source.excerpt
    assert "valuation：状态 not_covered，分数 未覆盖，来源 未覆盖" in context.scorecard_source.excerpt
    assert repository.get_sources(["financial-1"])[0].source_id == "financial-1"


def test_context_conveys_p2_risk_not_covered_without_claiming_no_risk(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "research.sqlite3")

    context = build_scorecard_research_context(repository, make_card(source_ids=()), "贵州茅台")

    assert "风险核查未覆盖：质押；减持。" in context.scorecard_source.excerpt
    assert "无风险" not in context.scorecard_source.excerpt
    assert "未发现风险" not in context.scorecard_source.excerpt
    assert context.event.metadata["hard_risk_triggered"] is False
    assert context.event.metadata["risk_not_covered_count"] == 2


def test_context_is_read_only_and_style_fingerprint_prevents_same_time_collisions(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "research.sqlite3")
    repository.upsert_sources([
        SourceReference(source_id="financial-1", source_type="financial", title="财务来源", published_at=NOW)
    ])
    before_source_ids = [item.source_id for item in repository.get_sources()]

    balanced = build_scorecard_research_context(repository, make_card(source_ids=("financial-1",)), "贵州茅台")
    value = build_scorecard_research_context(
        repository,
        make_card(source_ids=("financial-1",), style=ResearchStyle.VALUE),
        "贵州茅台",
    )

    assert balanced.scorecard_id != value.scorecard_id
    assert balanced.scorecard_source.source_id != value.scorecard_source.source_id
    assert balanced.event.event_id != value.event.event_id
    assert balanced.event.metadata["scorecard_id"] == balanced.scorecard_id
    assert value.event.metadata["scorecard_id"] == value.scorecard_id
    assert [item.source_id for item in repository.get_sources()] == before_source_ids


def test_context_exposes_full_deterministic_scorecard_semantics(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "research.sqlite3")
    repository.upsert_sources([
        SourceReference(source_id=source_id, source_type="financial", title=source_id, published_at=NOW)
        for source_id in ("financial-1", "risk-1", "risk-penalty-1")
    ])
    hard_flag = HardRiskFlag(
        code="st_delisting", label="ST/退市风险标识", source_id="risk-1"
    )
    card = make_card(source_ids=("financial-1", "risk-1")).model_copy(
        update={
            "rating": AttentionRating.AVOID,
            "hard_risk_triggered": True,
            "hard_risk_flags": (hard_flag,),
            "deep_research_eligible": False,
            "risk_penalty": 5,
            "risk_penalty_source_ids": ("risk-penalty-1",),
            "factor_details": {
                "fundamental": {
                    "score": 80.0, "weight": 35.0, "contribution": 46.67,
                    "status": "available", "source_ids": ("financial-1",),
                }
            },
        }
    )

    context = build_scorecard_research_context(repository, card, "贵州茅台")

    excerpt = context.scorecard_source.excerpt
    assert "评分风格 balanced，行业模板 non_financial，可生成深度研究简报：否" in excerpt
    assert "来源 financial-1，权重 35，贡献 46.67" in excerpt
    assert "软风险扣分 5，扣分来源 risk-penalty-1" in excerpt
    assert "硬风险标志：ST/退市风险标识（st_delisting，来源 risk-1）" in excerpt


def test_context_marks_unresolved_hard_and_soft_risk_sources_as_non_usable(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "research.sqlite3")
    hard_flag = HardRiskFlag(
        code="st_delisting", label="ST/退市风险标识", source_id="risk-1"
    )
    card = make_card(source_ids=("risk-1",)).model_copy(
        update={
            "rating": AttentionRating.AVOID,
            "hard_risk_triggered": True,
            "hard_risk_flags": (hard_flag,),
            "deep_research_eligible": False,
            "risk_penalty": 5,
            "risk_penalty_source_ids": ("risk-penalty-1",),
        }
    )

    context = build_scorecard_research_context(repository, card, "贵州茅台")

    assert "扣分来源 risk-penalty-1（上下文不可解析，非可用证据）" in context.scorecard_source.excerpt
    assert "来源 risk-1（上下文不可解析，非可用证据）" in context.scorecard_source.excerpt


def test_context_freezes_supplemental_technical_facts_without_mutating_scorecard(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "research.sqlite3")
    card = make_card(source_ids=("financial-1",))
    technical_snapshot = SourceReference(
        source_id="technical-snapshot-600519.SH-20260725", source_type="market",
        title="技术面事实包", published_at=NOW,
        excerpt="MA5=1500；MA20=1480；MACD DIF=2.1；资金流未覆盖。",
    )
    evidence = TechnicalResearchEvidence(
        snapshot=build_technical_snapshot(()), technical_source=technical_snapshot,
        data_gaps=("资金流来源不可用",),
    )

    context = build_scorecard_research_context(
        repository, card, "贵州茅台", technical_evidence=evidence,
    )

    assert card.source_ids == ("financial-1",)
    assert technical_snapshot.source_id in context.event.source_ids
    assert technical_snapshot in context.sources
    assert "资金流来源不可用" in context.data_gaps
    boundary = context.boundary()
    assert technical_snapshot.source_id in boundary.frozen_evidence_ids()
    assert boundary.allowed_source_ids_for(
        "technical_analyst", {source.source_id: source for source in context.sources}
    ) == (technical_snapshot.source_id,)


def test_context_freezes_raw_daily_sources_and_structured_technical_snapshot(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "research.sqlite3")
    daily = SourceReference(
        source_id="daily-600519-20260725", source_type="market", title="真实日线",
        published_at=NOW, excerpt="OHLCV",
    )
    evidence = TechnicalResearchEvidence(
        snapshot=build_technical_snapshot(()),
        technical_source=SourceReference(
            source_id="technical-snapshot-600519.SH-20260725", source_type="market",
            title="技术面事实包", published_at=NOW,
        ),
        daily_sources=(daily,),
    )

    context = build_scorecard_research_context(repository, make_card(source_ids=()), "贵州茅台", technical_evidence=evidence)

    assert daily in context.sources
    assert daily.source_id in context.boundary().frozen_evidence_ids()
    assert json.loads(context.event.metadata["technical_snapshot_json"])["bar_count"] == 0


def test_context_deduplicates_equal_supplemental_source_id(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "research.sqlite3")
    shared = SourceReference(
        source_id="financial-1", source_type="financial", title="财务来源",
        published_at=NOW, excerpt="可验证财务事实",
    )
    repository.upsert_sources([shared])
    evidence = TechnicalResearchEvidence(
        snapshot=build_technical_snapshot(()), technical_source=shared,
    )

    context = build_scorecard_research_context(
        repository, make_card(source_ids=("financial-1",)), "贵州茅台",
        technical_evidence=evidence,
    )

    assert [source.source_id for source in context.sources].count("financial-1") == 1
    assert context.event.source_ids.count("financial-1") == 1


def test_context_rejects_conflicting_duplicate_source_id(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "research.sqlite3")
    repository.upsert_sources([
        SourceReference(
            source_id="financial-1", source_type="financial", title="财务来源",
            published_at=NOW, excerpt="已冻结的可验证财务事实",
        )
    ])
    conflicting = SourceReference(
        source_id="financial-1", source_type="market", title="冲突来源",
        published_at=NOW, excerpt="不能覆盖已解析来源。",
    )
    evidence = TechnicalResearchEvidence(
        snapshot=build_technical_snapshot(()), technical_source=conflicting,
    )

    with pytest.raises(ValueError, match="冲突"):
        build_scorecard_research_context(
            repository, make_card(source_ids=("financial-1",)), "贵州茅台",
            technical_evidence=evidence,
        )
