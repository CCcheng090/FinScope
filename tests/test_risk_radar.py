from __future__ import annotations

from datetime import datetime, timedelta

from finscope.data.models import DailyBar
from finscope.research import FinancialSnapshot, HardRiskCheck, RiskCheckStatus, RiskSnapshot
from finscope.services.risk_radar import build_risk_radar


NOW = datetime(2026, 7, 27, 15, 0)
CODE = "002354.SZ"


def _bars() -> tuple[DailyBar, ...]:
    return tuple(
        DailyBar(
            ts_code=CODE,
            traded_at=NOW - timedelta(days=30 - index),
            open=15 if index % 4 in (0, 1) else 10,
            high=(15 if index % 4 in (0, 1) else 10) * 1.02,
            low=(15 if index % 4 in (0, 1) else 10) * 0.98,
            close=15 if index % 4 in (0, 1) else 10,
            volume=100_000,
            source_id=f"daily-{index}",
        )
        for index in range(25)
    )


def _risk_snapshot() -> RiskSnapshot:
    return RiskSnapshot(
        ts_code=CODE,
        as_of=NOW,
        checks=(
            HardRiskCheck(risk_type="st_delisting", status=RiskCheckStatus.VERIFIED_ABSENT, as_of=NOW, source_ids=("st-source",), summary="已核查 ST 标识。"),
            HardRiskCheck(risk_type="earnings_warning", status=RiskCheckStatus.VERIFIED_ABSENT, as_of=NOW, source_ids=("forecast-source",), summary="已核查业绩预告。"),
            HardRiskCheck(risk_type="major_negative_announcement", status=RiskCheckStatus.VERIFIED_ABSENT, as_of=NOW, source_ids=("announcement-source",), summary="已核查官方公告。"),
        ),
    )


def _financial() -> FinancialSnapshot:
    return FinancialSnapshot(
        report_period_end=datetime(2026, 3, 31),
        published_at=NOW,
        source_id="financial-source",
        revenue_yoy=12,
        net_profit_yoy=20,
        roe=3,
        operating_cashflow=0.4,
        operating_cashflow_unit="CNY/share",
        debt_to_asset=28,
        net_profit_margin=8,
        gross_profit_margin=30,
        current_ratio=2.4,
        quick_ratio=2.2,
        cash_ratio=1.1,
    )


def test_risk_radar_contains_five_auditable_dimensions_when_cached_facts_are_complete() -> None:
    points = build_risk_radar(bars=_bars(), financial=_financial(), risk_snapshot=_risk_snapshot())

    assert [point.key for point in points] == ["hard_risk", "earnings", "financial", "market", "announcement"]
    assert all(point.state == "available" for point in points)
    assert all(point.value is not None and 0 <= point.value <= 100 for point in points)
    assert points[0].source_ids == ("st-source",)
    assert points[2].source_ids == ("financial-source",)
    assert len(points[3].source_ids) == 20
    assert 50 < points[3].value < 90


def test_risk_radar_marks_missing_dimensions_uncovered_instead_of_zero() -> None:
    points = build_risk_radar(bars=(), financial=None, risk_snapshot=None)

    assert all(point.state == "not_covered" and point.value is None for point in points)


def test_earnings_axis_rises_when_a_verified_absent_forecast_is_paired_with_deteriorating_results() -> None:
    financial = _financial().model_copy(update={"revenue_yoy": -30, "net_profit_yoy": -80, "net_profit_margin": -5})

    points = build_risk_radar(bars=_bars(), financial=financial, risk_snapshot=_risk_snapshot())

    earnings = next(point for point in points if point.key == "earnings")
    assert earnings.value is not None and earnings.value > 50
