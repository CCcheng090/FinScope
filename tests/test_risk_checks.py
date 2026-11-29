from __future__ import annotations

from datetime import datetime, timedelta

from finscope.research.facts import RiskCheckStatus, VerifiedEvent
from finscope.research.risk_checks import (
    EARNINGS_WARNING,
    MAJOR_NEGATIVE_ANNOUNCEMENT,
    ST_DELISTING,
    VerifiedSecurityName,
    build_hard_risk_snapshot,
)


AS_OF = datetime(2026, 7, 25, 18, 0)
CODE = "600519.SH"


def event(
    *,
    event_id: str,
    kind: str,
    title: str,
    verified: bool = True,
    occurred_at: datetime = AS_OF,
    ts_code: str = CODE,
) -> VerifiedEvent:
    return VerifiedEvent(
        event_id=event_id,
        ts_code=ts_code,
        kind=kind,
        title=title,
        occurred_at=occurred_at,
        source_id=f"source-{event_id}",
        verified=verified,
    )


def by_type(snapshot, risk_type: str):
    return next(item for item in snapshot.checks if item.risk_type == risk_type)


def test_verified_st_name_triggers_and_normal_name_is_verified_absent() -> None:
    risky = build_hard_risk_snapshot(
        ts_code=CODE,
        as_of=AS_OF,
        security_name=VerifiedSecurityName(
            name="*ST样例", as_of=AS_OF, source_id="exchange-name-1"
        ),
    )
    safe = build_hard_risk_snapshot(
        ts_code=CODE,
        as_of=AS_OF,
        security_name=VerifiedSecurityName(
            name="贵州茅台", as_of=AS_OF, source_id="exchange-name-2"
        ),
    )

    assert by_type(risky, ST_DELISTING).status is RiskCheckStatus.VERIFIED_PRESENT
    assert by_type(risky, ST_DELISTING).source_ids == ("exchange-name-1",)
    assert by_type(safe, ST_DELISTING).status is RiskCheckStatus.VERIFIED_ABSENT
    assert by_type(safe, ST_DELISTING).source_ids == ("exchange-name-2",)


def test_missing_unverified_or_future_security_name_is_not_covered() -> None:
    facts = (
        None,
        VerifiedSecurityName(
            name="*ST样例", as_of=AS_OF, source_id="unverified", verified=False
        ),
        VerifiedSecurityName(
            name="*ST样例",
            as_of=AS_OF + timedelta(days=1),
            source_id="future-name",
        ),
    )

    for fact in facts:
        snapshot = build_hard_risk_snapshot(
            ts_code=CODE, as_of=AS_OF, security_name=fact
        )
        check = by_type(snapshot, ST_DELISTING)
        assert check.status is RiskCheckStatus.NOT_COVERED
        assert check.source_ids == ()


def test_verified_loss_forecast_triggers_earnings_hard_risk() -> None:
    snapshot = build_hard_risk_snapshot(
        ts_code=CODE,
        as_of=AS_OF,
        performance_forecasts=(
            event(
                event_id="loss",
                kind="performance_forecast",
                title="2026年半年度业绩预亏公告",
            ),
        ),
    )

    check = by_type(snapshot, EARNINGS_WARNING)
    assert check.status is RiskCheckStatus.VERIFIED_PRESENT
    assert check.source_ids == ("source-loss",)
    assert snapshot.active_flags[0].source_id == "source-loss"


def test_empty_positive_unverified_cross_stock_and_future_forecasts_do_not_prove_absence() -> None:
    ignored = (
        event(event_id="positive", kind="performance_forecast", title="业绩预增公告"),
        event(
            event_id="unverified",
            kind="performance_forecast",
            title="业绩预亏公告",
            verified=False,
        ),
        event(
            event_id="other-stock",
            kind="performance_forecast",
            title="业绩预亏公告",
            ts_code="000001.SZ",
        ),
        event(
            event_id="future",
            kind="performance_forecast",
            title="业绩预亏公告",
            occurred_at=AS_OF + timedelta(seconds=1),
        ),
    )

    snapshot = build_hard_risk_snapshot(
        ts_code=CODE, as_of=AS_OF, performance_forecasts=ignored
    )
    check = by_type(snapshot, EARNINGS_WARNING)
    assert check.status is RiskCheckStatus.NOT_COVERED
    assert check.source_ids == ()


def test_explicit_source_coverage_can_verify_no_matching_hard_risk() -> None:
    snapshot = build_hard_risk_snapshot(
        ts_code=CODE,
        as_of=AS_OF,
        performance_forecasts=(
            event(event_id="positive-covered", kind="performance_forecast", title="业绩预增公告"),
        ),
        performance_forecast_coverage_source_ids=("forecast-coverage",),
        official_announcements=(
            event(event_id="routine", kind="company_announcement", title="关于董事辞职的公告"),
        ),
        official_announcement_coverage_source_ids=("announcement-coverage",),
    )

    assert by_type(snapshot, EARNINGS_WARNING).status is RiskCheckStatus.VERIFIED_ABSENT
    assert by_type(snapshot, EARNINGS_WARNING).source_ids == ("forecast-coverage",)
    assert by_type(snapshot, MAJOR_NEGATIVE_ANNOUNCEMENT).status is RiskCheckStatus.VERIFIED_ABSENT
    assert by_type(snapshot, MAJOR_NEGATIVE_ANNOUNCEMENT).source_ids == ("announcement-coverage",)


def test_verified_major_negative_official_announcement_triggers() -> None:
    snapshot = build_hard_risk_snapshot(
        ts_code=CODE,
        as_of=AS_OF,
        official_announcements=(
            event(
                event_id="investigation",
                kind="official_announcement",
                title="关于公司被中国证监会立案调查的公告",
            ),
        ),
    )

    check = by_type(snapshot, MAJOR_NEGATIVE_ANNOUNCEMENT)
    assert check.status is RiskCheckStatus.VERIFIED_PRESENT
    assert check.source_ids == ("source-investigation",)


def test_news_and_empty_announcement_list_never_imply_no_major_risk() -> None:
    news = event(
        event_id="news",
        kind="news",
        title="媒体称公司可能因重大违法被立案调查",
    )

    for announcements in ((), (news,)):
        snapshot = build_hard_risk_snapshot(
            ts_code=CODE,
            as_of=AS_OF,
            official_announcements=announcements,
        )
        check = by_type(snapshot, MAJOR_NEGATIVE_ANNOUNCEMENT)
        assert check.status is RiskCheckStatus.NOT_COVERED
        assert check.source_ids == ()


def test_snapshot_always_contains_exactly_three_declared_scopes() -> None:
    snapshot = build_hard_risk_snapshot(ts_code=CODE, as_of=AS_OF)

    assert {item.risk_type for item in snapshot.checks} == {
        ST_DELISTING,
        EARNINGS_WARNING,
        MAJOR_NEGATIVE_ANNOUNCEMENT,
    }
    assert all(item.status is RiskCheckStatus.NOT_COVERED for item in snapshot.checks)
    assert snapshot.active_flags == ()
