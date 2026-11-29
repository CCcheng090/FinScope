from pathlib import Path

from finscope.agents.evidence_packet import build_market_evidence_packet
from finscope.data import DemoProvider
from finscope.services import run_provider_pipeline
from finscope.signals import detect_market_events


DEMO_PATH = Path(__file__).parents[1] / "data" / "demo" / "market_snapshot.json"


def test_market_packet_contains_specific_quantitative_context() -> None:
    provider = DemoProvider.from_json(DEMO_PATH)
    event = detect_market_events(provider)[0]

    packet = build_market_evidence_packet(
        event, provider.get_daily_bars(event.ts_code)
    )

    assert packet is not None
    assert packet.source.source_id.startswith("derived-market-")
    assert packet.metrics["sample_days"] >= 2
    assert "5日均线" in packet.source.excerpt
    assert "量比" in packet.source.excerpt
    assert "20日区间" in packet.source.excerpt


def test_provider_pipeline_exposes_derived_packet_as_an_auditable_source() -> None:
    result = run_provider_pipeline(DemoProvider.from_json(DEMO_PATH))

    for brief in result.briefs:
        source_id = f"derived-market-{brief.event.event_id}"
        assert source_id in result.sources
