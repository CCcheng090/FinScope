"""FinScope application package."""

from .models import AgentAssessment, ResearchBrief, SourceReference, StockEvent

__all__ = [
    "AgentAssessment",
    "ResearchBrief",
    "SourceReference",
    "StockEvent",
]

__version__ = "1.0.0"
