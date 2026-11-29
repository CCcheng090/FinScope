from finscope.data import DemoProvider
from finscope.models import EventType, RiskLevel
from finscope.signals import SignalRuleConfig
from finscope.services.demo_pipeline import (
    default_snapshot_path,
    run_demo_pipeline,
    run_provider_pipeline,
)


def test_offline_demo_pipeline_is_traceable_end_to_end() -> None:
    result = run_demo_pipeline()

    assert len(result.briefs) == 3
    assert {brief.event.event_type for brief in result.briefs} == {
        EventType.PRICE_ANOMALY,
        EventType.VOLUME_ANOMALY,
        EventType.TREND_CHANGE,
    }
    brief = next(
        item for item in result.briefs if item.event.event_type == EventType.VOLUME_ANOMALY
    )
    assert brief.event.ts_code == "000001.SZ"
    assert brief.event.event_type == EventType.VOLUME_ANOMALY
    assert brief.risk_level == RiskLevel.MEDIUM
    assert brief.evidence_completeness == 1.0
    assert len(brief.assessments) == 4
    assert set(brief.event.source_ids) <= set(result.sources)
    assert all(
        set(assessment.evidence_ids) <= set(result.sources)
        for assessment in brief.assessments
    )


def test_offline_demo_pipeline_can_return_no_events() -> None:
    result = run_demo_pipeline(
        config=SignalRuleConfig(
            volume_enabled=False,
            price_enabled=False,
            trend_enabled=False,
        )
    )

    assert result.briefs == ()
    assert result.sources == {}


def test_provider_pipeline_matches_demo_pipeline() -> None:
    provider = DemoProvider.from_json(default_snapshot_path())

    direct = run_provider_pipeline(provider)
    wrapped = run_demo_pipeline()

    assert direct.briefs[0].model_dump(exclude={"generated_at"}) == wrapped.briefs[
        0
    ].model_dump(exclude={"generated_at"})
    assert direct.sources == wrapped.sources
