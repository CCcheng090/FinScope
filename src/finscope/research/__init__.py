"""Deterministic research scoring and risk policy contracts."""

from .scoring import (
    AttentionRating,
    FactorStatus,
    FactorStatus,
    FinancialSnapshot,
    HardRiskFlag,
    IndustryProfile,
    RATING_LABELS,
    IndustryKind,
    ResearchScorecard,
    ResearchStyle,
    ScorePolicy,
    build_scorecard,
)
from .facts import (
    FactAvailability,
    FactDomain,
    HardRiskCheck,
    RiskCheckStatus,
    RiskSnapshot,
    SourceStatus,
    ValuationSnapshot,
    VerifiedEvent,
    VerifiedRiskPenalty,
)
from .contracts import ScorecardResearchBoundary

__all__ = [
    "AttentionRating",
    "FactorStatus",
    "FactorStatus",
    "FinancialSnapshot",
    "HardRiskFlag",
    "IndustryProfile",
    "RATING_LABELS",
    "IndustryKind",
    "ResearchScorecard",
    "ResearchStyle",
    "ScorePolicy",
    "build_scorecard",
    "FactAvailability",
    "FactDomain",
    "HardRiskCheck",
    "RiskCheckStatus",
    "RiskSnapshot",
    "SourceStatus",
    "ValuationSnapshot",
    "VerifiedEvent",
    "VerifiedRiskPenalty",
    "ScorecardResearchBoundary",
]
