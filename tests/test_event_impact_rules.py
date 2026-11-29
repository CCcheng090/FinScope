from datetime import datetime

from finscope.research import VerifiedEvent
from finscope.services.event_impact_rules import (
    PERFORMANCE_FORECAST_IMPACT_RULE_VERSION,
    classify_event_impact,
)


AS_OF = datetime(2026, 7, 15)


def _event(*, title: str, kind: str = "performance_forecast") -> VerifiedEvent:
    return VerifiedEvent(
        event_id="event-1",
        ts_code="002354.SZ",
        kind=kind,
        title=title,
        occurred_at=AS_OF,
        source_id="official-source-1",
        verified=True,
    )


def test_classifies_an_attributable_profit_growth_forecast_with_a_versioned_rule() -> None:
    event = _event(
        title="业绩预告：预计2026年1-6月归属于上市公司股东的净利润盈利:3,500万元至4,500万元,同比上年增长:48.18%至90.52%。"
    )

    classified = classify_event_impact(event)

    assert classified.deterministic_impact == "positive"
    assert classified.impact_rule_version == PERFORMANCE_FORECAST_IMPACT_RULE_VERSION
    assert classified.source_id == event.source_id


def test_does_not_treat_an_eps_forecast_as_a_second_positive_event() -> None:
    event = _event(title="业绩预告：预计2026年1-6月每股收益盈利:0.0212元至0.0272元。")

    classified = classify_event_impact(event)

    assert classified.deterministic_impact is None
    assert classified.impact_rule_version is None


def test_leaves_loss_forecasts_for_the_hard_risk_circuit_breaker() -> None:
    event = _event(title="业绩预告：预计2026年1-6月归属于上市公司股东的净利润预亏:3,500万元至4,500万元。")

    classified = classify_event_impact(event)

    assert classified.deterministic_impact is None
    assert classified.impact_rule_version is None


def test_does_not_infer_impact_from_an_ordinary_company_announcement() -> None:
    event = _event(
        kind="company_announcement",
        title="关于变更独立财务顾问主办人的公告",
    )

    classified = classify_event_impact(event)

    assert classified.deterministic_impact is None
    assert classified.impact_rule_version is None
