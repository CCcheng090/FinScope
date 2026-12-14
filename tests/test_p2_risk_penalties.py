from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError

from finscope.data import DailyBar
from finscope.research import FactorStatus, VerifiedRiskPenalty as ExportedRiskPenalty
from finscope.research.facts import ValuationSnapshot, VerifiedEvent, VerifiedRiskPenalty
from finscope.research.scoring import (
    AttentionRating,
    FinancialSnapshot,
    HardRiskFlag,
    IndustryKind,
    build_scorecard,
)


AS_OF = datetime(2026, 7, 24)


def _bars() -> list[DailyBar]:
    return [
        DailyBar(
            ts_code="000001.SZ",
            traded_at=AS_OF - timedelta(days=59 - index),
            open=10 + index * 0.1,
            high=10.3 + index * 0.1,
            low=9.9 + index * 0.1,
            close=10.1 + index * 0.1,
            volume=1000 + index * 10,
            source_id=f"market-{index}",
        )
        for index in range(60)
    ]


def _financials() -> FinancialSnapshot:
    return FinancialSnapshot(
        report_period_end=datetime(2026, 3, 31),
        published_at=datetime(2026, 4, 28),
        source_id="financial-000001-20260331",
        revenue_yoy=15.0,
        net_profit_yoy=18.0,
        roe=12.0,
        operating_cashflow=100.0,
        debt_to_asset=45.0,
    )


def _scorecard(**changes: object):
    values: dict[str, object] = {
        "ts_code": "000001.SZ",
        "as_of": AS_OF,
        "industry_kind": IndustryKind.NON_FINANCIAL,
        "bars": _bars(),
        "financial_snapshot": _financials(),
        "valuation_score": 100.0,
        "event_score": 100.0,
    }
    values.update(changes)
    return build_scorecard(**values)


def test_verified_risk_penalty_requires_true_verification_and_a_source() -> None:
    with pytest.raises(ValidationError):
        VerifiedRiskPenalty(
            code="pledge",
            label="股权质押比例过高",
            points=5,
            source_id="risk-source-1",
            verified=False,
        )

    with pytest.raises(ValidationError):
        VerifiedRiskPenalty(
            code="pledge",
            label="股权质押比例过高",
            points=0,
            source_id="risk-source-1",
        )


def test_verified_soft_risks_are_capped_and_their_evidence_is_auditable() -> None:
    card = _scorecard(
        additional_source_ids=("extra-a", "risk-b", "extra-b"),
        verified_risk_penalties=(
            VerifiedRiskPenalty(code="pledge", label="高比例质押", points=10, source_id="risk-a"),
            VerifiedRiskPenalty(code="reduction", label="减持计划", points=20, source_id="risk-b"),
            VerifiedRiskPenalty(code="unlock", label="限售解禁", points=2, source_id="risk-a"),
        ),
    )

    assert card.base_score > card.score
    assert card.risk_penalty == 25
    assert card.score == max(0, round(card.base_score - card.risk_penalty, 2))
    assert card.risk_penalty_source_ids == ("risk-a", "risk-b")
    assert card.source_ids[-4:] == ("extra-a", "risk-b", "extra-b", "risk-a")


def test_hard_risk_is_avoid_without_a_second_penalty_for_same_evidence() -> None:
    card = _scorecard(
        hard_risks=[HardRiskFlag(code="st", label="ST/退市风险", source_id="official-risk-1")],
        verified_risk_penalties=(
            VerifiedRiskPenalty(code="st", label="ST/退市风险", points=25, source_id="official-risk-1"),
        ),
    )

    assert card.rating is AttentionRating.STRONG_BEAR
    assert card.hard_risk_triggered is True
    assert card.risk_penalty == 0
    assert card.risk_penalty_source_ids == ()


def test_auditless_legacy_numeric_penalty_is_ignored() -> None:
    card = _scorecard(risk_penalty=25)

    assert card.risk_penalty == 0
    assert card.base_score == card.score


def test_stale_official_event_is_not_an_event_score_or_a_source() -> None:
    event = VerifiedEvent(
        event_id="stale-positive-announcement",
        ts_code="000001.SZ",
        kind="official_announcement",
        title="过期利好公告",
        occurred_at=AS_OF - timedelta(days=31),
        source_id="stale-official-source",
        verified=True,
        severity="positive",
        deterministic_impact="positive",
        impact_rule_version="announcement-impact-v1",
    )

    card = _scorecard(event_score=None, verified_events=(event,))

    assert card.factor_statuses["event"].value == "not_covered"
    assert card.factor_scores["event"] is None
    assert "stale-official-source" not in card.source_ids


def test_raw_factor_scores_are_ignored_without_source_backed_facts() -> None:
    card = _scorecard(valuation_score=100, event_score=100)

    assert card.factor_statuses["valuation"] is FactorStatus.NOT_COVERED
    assert card.factor_statuses["event"] is FactorStatus.NOT_COVERED
    assert card.factor_scores["valuation"] is None
    assert card.factor_scores["event"] is None
    assert "已忽略未审计的估值裸分数" in card.data_gaps
    assert "已忽略未审计的事件裸分数" in card.data_gaps


def test_unverified_valuation_percentiles_are_not_scored() -> None:
    valuation = ValuationSnapshot(
        ts_code="000001.SZ",
        as_of=AS_OF,
        source_ids=("unverified-valuation-source",),
        pe_ttm=10,
        pb=2,
        industry_pe_percentile=0.1,
        industry_pb_percentile=0.2,
        source_verified=False,
    )

    card = _scorecard(valuation_score=None, event_score=None, valuation_snapshot=valuation)

    assert card.factor_statuses["valuation"] is FactorStatus.NOT_COVERED
    assert card.factor_scores["valuation"] is None
    assert "估值来源不可验证" in card.data_gaps
    assert "unverified-valuation-source" not in card.source_ids


def test_duplicate_verified_risk_fact_is_deducted_once_and_factor_sources_are_explicit() -> None:
    valuation = ValuationSnapshot(
        ts_code="000001.SZ",
        as_of=AS_OF,
        source_ids=("valuation-source",),
            pe_ttm=10,
            pb=2,
            industry_pe_percentile=0.1,
            industry_pb_percentile=0.2,
            valuation_method="tushare_daily_basic_exact_industry",
            valuation_method_version="v1",
            pe_peer_count=10,
            pb_peer_count=10,
            peer_evidence_source_id="valuation-source",
        )
    event = VerifiedEvent(
        event_id="official-event",
        ts_code="000001.SZ",
        kind="official_announcement",
        title="已验证公告",
        occurred_at=AS_OF,
        source_id="event-source",
        verified=True,
        severity="positive",
        deterministic_impact="positive",
        impact_rule_version="announcement-impact-v1",
    )
    penalty = VerifiedRiskPenalty(
        code="pledge", label="高比例质押", points=5, source_id="risk-source"
    )

    card = _scorecard(
        valuation_score=None,
        event_score=None,
        valuation_snapshot=valuation,
        verified_events=(event,),
        verified_risk_penalties=(penalty, penalty),
    )

    assert card.risk_penalty == 5
    assert card.factor_details["fundamental"]["source_ids"] == ("financial-000001-20260331",)
    assert card.factor_details["valuation"]["source_ids"] == ("valuation-source",)
    assert card.factor_details["technical"]["source_ids"] == tuple(f"market-{index}" for index in range(60))
    assert card.factor_details["event"]["source_ids"] == ("event-source",)


def test_factor_status_and_verified_risk_penalty_are_research_exports() -> None:
    assert FactorStatus.AVAILABLE.value == "available"
    assert ExportedRiskPenalty is VerifiedRiskPenalty
