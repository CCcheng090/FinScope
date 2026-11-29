"""Deterministic market event detectors."""

from .config import SignalRuleConfig
from .engine import detect_market_events
from .price import detect_price_anomalies
from .trend import detect_trend_changes
from .volume import detect_volume_anomalies

__all__ = [
    "SignalRuleConfig",
    "detect_market_events",
    "detect_price_anomalies",
    "detect_trend_changes",
    "detect_volume_anomalies",
]
