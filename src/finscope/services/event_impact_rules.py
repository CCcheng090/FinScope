"""Conservative, versioned classifications for structured event facts.

Only a narrow subset of the official performance-forecast feed is classified.
Unmatched events deliberately retain no impact contract, so the scoring layer
can disclose the coverage gap instead of treating text or news sentiment as a
deterministic fact.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from finscope.research import VerifiedEvent


PERFORMANCE_FORECAST_IMPACT_RULE_VERSION = "performance-forecast-impact-v1"

_ATTRIBUTABLE_PROFIT_GROWTH = re.compile(
    r"归属于上市公司股东.{0,24}净利润.{0,96}(?:同比.{0,24}(?:增长|上升)|预增|扭亏)"
)
_HARD_RISK_FORECAST_TERMS = (
    "预亏", "首亏", "续亏", "由盈转亏", "扭盈为亏", "亏损", "下修", "下调",
)


def classify_event_impact(event: VerifiedEvent) -> VerifiedEvent:
    """Attach an audited positive impact only to one unambiguous forecast fact.

    Loss and downward-revision wording remains unclassified here because the
    hard-risk circuit breaker owns those safety-critical cases.  This prevents
    the same evidence from quietly affecting both the event factor and a hard
    risk decision.
    """

    if event.deterministic_impact is not None:
        return event
    if event.kind.strip().lower() != "performance_forecast":
        return event
    text = event.title.strip()
    if any(term in text for term in _HARD_RISK_FORECAST_TERMS):
        return event
    if _ATTRIBUTABLE_PROFIT_GROWTH.search(text) is None:
        return event
    return event.model_copy(update={
        "deterministic_impact": "positive",
        "impact_rule_version": PERFORMANCE_FORECAST_IMPACT_RULE_VERSION,
    })


def classify_event_impacts(events: Iterable[VerifiedEvent]) -> tuple[VerifiedEvent, ...]:
    """Classify a refresh batch without mutating the provider's source facts."""

    return tuple(classify_event_impact(event) for event in events)
