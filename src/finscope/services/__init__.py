"""Application-level services exposed through side-effect-free lazy imports."""

from __future__ import annotations

from importlib import import_module
from typing import Any


_LAZY_EXPORTS = {
    "DemoPipelineResult": (".demo_pipeline", "DemoPipelineResult"),
    "run_demo_pipeline": (".demo_pipeline", "run_demo_pipeline"),
    "run_provider_pipeline": (".demo_pipeline", "run_provider_pipeline"),
    "SyncResult": (".sync", "SyncResult"),
    "SyncService": (".sync", "SyncService"),
    "ScanResult": (".research_scan", "ScanResult"),
    "scan_watchlist_from_cache": (".research_scan", "scan_watchlist_from_cache"),
    "FinancialFetch": (".financial_refresh", "FinancialFetch"),
    "FinancialRefreshResult": (".financial_refresh", "FinancialRefreshResult"),
    "FinancialRefreshService": (".financial_refresh", "FinancialRefreshService"),
    "AKShareFinancialProvider": (".akshare_financial", "AKShareFinancialProvider"),
    "TushareFinancialProvider": (".tushare_financial", "TushareFinancialProvider"),
    "ScorecardResearchContext": (".scorecard_research", "ScorecardResearchContext"),
    "build_scorecard_research_context": (".scorecard_research", "build_scorecard_research_context"),
    "ScheduledScanOutcome": (".scheduled_scan", "ScheduledScanOutcome"),
    "run_scheduled_cache_scan": (".scheduled_scan", "run_scheduled_cache_scan"),
    "recalculate_watchlist_from_cache": (".scheduled_scan", "recalculate_watchlist_from_cache"),
}

__all__ = list(_LAZY_EXPORTS)


def __getattr__(name: str) -> Any:
    try:
        module_name, attribute_name = _LAZY_EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(name) from exc
    value = getattr(import_module(module_name, __name__), attribute_name)
    globals()[name] = value
    return value
