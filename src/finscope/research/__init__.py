"""Deterministic research scoring and risk policy contracts."""

from .scoring import (
    AttentionRating,
    FactorStatus,
    FinancialSnapshot,
    HardRiskFlag,
    IndustryProfile,
    RATING_LABELS,
    IndustryKind,
    ResearchScorecard,
    ResearchStyle,
    STRATEGY_WEIGHTS,
    ScorePolicy,
    build_scorecard,
    compute_strategy_score,
)
from .technical_ratings import (
    TechnicalRatingResult,
    VoteGroupSummary,
    evaluate_technical_ratings,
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
    "STRATEGY_WEIGHTS",
    "ScorePolicy",
    "build_scorecard",
    "compute_strategy_score",
    "TechnicalRatingResult",
    "VoteGroupSummary",
    "evaluate_technical_ratings",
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
