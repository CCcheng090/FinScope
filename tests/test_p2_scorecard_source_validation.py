from __future__ import annotations

import json
from datetime import datetime

import pytest

from finscope.models import SourceReference
from finscope.research import AttentionRating, HardRiskFlag, IndustryKind, ResearchScorecard, ResearchStyle
from finscope.storage import SQLiteRepository


AS_OF = datetime(2026, 7, 25, 15, 0)
CODE = "600519.SH"


def _source(source_id: str) -> SourceReference:
    return SourceReference(
        source_id=source_id,
        source_type="demo",
        title=source_id,
        published_at=AS_OF,
        excerpt="可解析的测试来源",
    )


def _scorecard(**overrides: object) -> ResearchScorecard:
    data: dict[str, object] = {
        "ts_code": CODE,
        "as_of": AS_OF,
        "style": ResearchStyle.BALANCED,
        "industry_kind": IndustryKind.NON_FINANCIAL,
        "score": 65,
        "rating": AttentionRating.MODERATE,
        "coverage_rate": 0.8,
        "factor_scores": {
            "fundamental": 70,
            "valuation": 60,
            "technical": 65,
            "event": None,
        },
        "factor_details": {
            "fundamental": {"source_ids": ("factor-source",)},
        },
        "base_score": 65,
        "risk_penalty": 0,
        "risk_penalty_source_ids": (),
        "hard_risk_triggered": False,
        "hard_risk_flags": (),
        "source_ids": ("card-source",),
        "policy_version": "attention-v2",
        "deep_research_eligible": True,
    }
    data.update(overrides)
    return ResearchScorecard.model_validate(data)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("source_ids", ("ghost-card",)),
        ("risk_penalty_source_ids", ("ghost-penalty",)),
        (
            "hard_risk_flags",
            (HardRiskFlag(code="st_delisting", label="ST", source_id="ghost-hard"),),
        ),
        ("factor_details", {"fundamental": {"source_ids": "ghost-factor"}}),
    ],
)
def test_save_scorecards_rejects_each_unresolvable_causal_source(
    tmp_path, field: str, replacement: object
) -> None:
    repository = SQLiteRepository(tmp_path / "scorecard-source-validation.sqlite3")
    repository.upsert_sources([
        _source("card-source"),
        _source("factor-source"),
        _source("penalty-source"),
        _source("hard-source"),
    ])
    card = _scorecard(**{field: replacement})

    with pytest.raises(ValueError, match="ghost"):
        repository.save_scorecards([card])


def test_save_scorecards_persists_and_reloads_a_scorecard_with_resolvable_sources(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "sourced-scorecard.sqlite3")
    repository.upsert_sources([
        _source("card-source"),
        _source("factor-source"),
        _source("penalty-source"),
        _source("hard-source"),
    ])
    card = _scorecard(
        risk_penalty=5,
        risk_penalty_source_ids=("penalty-source",),
        hard_risk_triggered=True,
        rating=AttentionRating.AVOID,
        deep_research_eligible=False,
        hard_risk_flags=(HardRiskFlag(
            code="st_delisting", label="ST", source_id="hard-source"
        ),),
    )

    assert repository.save_scorecards([card]) == 1
    assert repository.list_latest_scorecards() == [card]


def test_list_latest_scorecards_reads_a_v1_json_row_without_p2_fields(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "legacy-scorecard.sqlite3")
    legacy = {
        "ts_code": CODE,
        "as_of": AS_OF.isoformat(),
        "style": "balanced",
        "industry_kind": "non_financial",
        "score": 55,
        "rating": "watch",
        "coverage_rate": 0.55,
        "factor_scores": {"fundamental": 55, "technical": 55},
        "hard_risk_triggered": False,
        "hard_risk_flags": [],
        "data_gaps": [],
        "risk_not_covered": [],
        "source_ids": [],
        "policy_version": "attention-v1",
        "deep_research_eligible": False,
    }
    with repository._connection() as connection:
        connection.execute(
            """INSERT INTO research_scorecards (
                scorecard_id, ts_code, as_of, style, scorecard_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?)""",
            (
                "legacy-card",
                CODE,
                AS_OF.isoformat(),
                "balanced",
                json.dumps(legacy),
                AS_OF.isoformat(),
            ),
        )
        connection.commit()

    restored = repository.list_latest_scorecards()

    assert len(restored) == 1
    assert restored[0].policy_version == "attention-v1"
    assert restored[0].factor_details == {}
    assert restored[0].risk_penalty_source_ids == ()
