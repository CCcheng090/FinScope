"""End-to-end offline pipeline used for development and reliable demonstrations."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from collections.abc import Callable

from finscope.data import DataProvider, DemoProvider
from finscope.agents.evidence_enrichment import EvidenceEnricher, EvidenceEnrichmentError
from finscope.agents.evidence_packet import build_market_evidence_packet
from finscope.graph import run_offline_workflow
from finscope.graph.errors import LLMWorkflowError
from finscope.models import ResearchBrief, SourceReference, StockEvent
from finscope.signals import SignalRuleConfig, detect_market_events


@dataclass(frozen=True, slots=True)
class DemoPipelineResult:
    briefs: tuple[ResearchBrief, ...]
    sources: dict[str, SourceReference]
    analysis_mode: str = "offline"
    llm_fallbacks: int = 0


def default_snapshot_path() -> Path:
    return Path(__file__).resolve().parents[3] / "data" / "demo" / "market_snapshot.json"


def run_demo_pipeline(
    snapshot_path: str | Path | None = None,
    *,
    lookback: int = 5,
    volume_threshold: float = 2.0,
    config: SignalRuleConfig | None = None,
    enabled_codes: set[str] | None = None,
) -> DemoPipelineResult:
    """Run data validation, signal detection, and evidence-backed analysis."""

    provider = DemoProvider.from_json(snapshot_path or default_snapshot_path())
    rules = config or SignalRuleConfig(
        volume_lookback=lookback,
        volume_threshold=volume_threshold,
    )
    return run_provider_pipeline(provider, config=rules, enabled_codes=enabled_codes)


def run_provider_pipeline(
    provider: DataProvider,
    *,
    config: SignalRuleConfig | None = None,
    enabled_codes: set[str] | None = None,
    workflow_runner: Callable[[StockEvent, list[SourceReference]], ResearchBrief] | None = None,
    evidence_enricher: EvidenceEnricher | None = None,
) -> DemoPipelineResult:
    """Run the same research pipeline against demo, live, or cached providers."""

    events = detect_market_events(provider, config=config)
    if enabled_codes is not None:
        events = [event for event in events if event.ts_code in enabled_codes]

    sources: dict[str, SourceReference] = {}
    briefs: list[ResearchBrief] = []
    llm_fallbacks = 0
    for event in events:
        event_sources = provider.get_sources(event.source_ids)
        packet = build_market_evidence_packet(
            event, provider.get_daily_bars(event.ts_code)
        )
        if packet is not None:
            event_sources.append(packet.source)
        if evidence_enricher is not None:
            try:
                event_sources.extend(evidence_enricher.enrich(event))
            except EvidenceEnrichmentError:
                # These endpoints are deliberately optional: never replace a
                # valid market signal with invented or stale external evidence.
                pass
        sources.update({source.source_id: source for source in event_sources})
        if workflow_runner is None:
            briefs.append(run_offline_workflow(event, event_sources))
            continue
        try:
            briefs.append(workflow_runner(event, event_sources))
        except LLMWorkflowError:
            llm_fallbacks += 1
            briefs.append(run_offline_workflow(event, event_sources))

    mode = "offline" if workflow_runner is None else (
        "llm" if llm_fallbacks == 0 else "llm_fallback"
    )
    return DemoPipelineResult(
        briefs=tuple(briefs), sources=sources,
        analysis_mode=mode, llm_fallbacks=llm_fallbacks,
    )
