"""Deterministic hard-risk checks built only from source-backed facts.

This module is intentionally conservative.  An empty event list is not proof
that a risk is absent, and a news article is not an official announcement.
Only facts explicitly verified by an upstream adapter can trigger a circuit
breaker.  Missing scope is represented by ``NOT_COVERED`` instead of a fake
negative conclusion.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from .facts import HardRiskCheck, RiskCheckStatus, RiskSnapshot, VerifiedEvent


ST_DELISTING = "st_delisting"
EARNINGS_WARNING = "earnings_warning"
MAJOR_NEGATIVE_ANNOUNCEMENT = "major_negative_announcement"


class VerifiedSecurityName(BaseModel):
    """A security name copied from a source-backed exchange/provider record."""

    model_config = ConfigDict(frozen=True, str_strip_whitespace=True)

    name: str = Field(min_length=1)
    as_of: datetime
    source_id: str = Field(min_length=1)
    verified: bool = True


_ST_DELISTING_NAME = re.compile(r"^(?:S?\*?ST|退市|[NC]?退)", re.IGNORECASE)

_FORECAST_KINDS = frozenset(
    {
        "performance_forecast",
        "earnings_forecast",
        "performance_forecast_revision",
        "业绩预告",
        "业绩预告修正",
    }
)
_OFFICIAL_ANNOUNCEMENT_KINDS = frozenset(
    {
        "announcement",
        "official_announcement",
        "company_announcement",
        "regulatory_announcement",
        "公司公告",
        "监管公告",
    }
)

_LOSS_FORECAST_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"预亏",
        r"首亏",
        r"续亏",
        r"由盈转亏",
        r"扭盈为亏",
        r"预计.{0,16}亏损",
    )
)
_DOWNWARD_REVISION_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"业绩.{0,8}(?:大幅)?下修",
        r"业绩预告.{0,8}(?:向下|下调)修正",
        r"下调.{0,8}业绩预告",
        r"预计净利润.{0,12}大幅下降",
    )
)
_MAJOR_NEGATIVE_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"重大违法",
        r"终止上市",
        r"暂停上市",
        r"退市风险警示",
        r"被.{0,8}立案调查",
        r"证监会.{0,8}立案",
        r"破产清算",
        r"债券.{0,6}违约",
        r"重大资产.{0,8}(?:冻结|查封)",
    )
)


def _contains(text: str, patterns: Iterable[re.Pattern[str]]) -> bool:
    return any(pattern.search(text) is not None for pattern in patterns)


def _eligible_events(
    events: Iterable[VerifiedEvent], *, ts_code: str, as_of: datetime, kinds: frozenset[str]
) -> tuple[VerifiedEvent, ...]:
    """Reject unverified, cross-security, future, and wrong-domain events."""

    return tuple(
        event
        for event in events
        if event.verified
        and event.ts_code == ts_code
        and event.occurred_at <= as_of
        and event.kind.strip().lower() in kinds
    )


def _not_covered(risk_type: str, as_of: datetime, summary: str) -> HardRiskCheck:
    return HardRiskCheck(
        risk_type=risk_type,
        status=RiskCheckStatus.NOT_COVERED,
        as_of=as_of,
        summary=summary,
    )


def check_st_delisting(
    *, as_of: datetime, security_name: VerifiedSecurityName | None
) -> HardRiskCheck:
    """Check ST/delisting markers from a verified security-name fact."""

    if security_name is None or not security_name.verified or security_name.as_of > as_of:
        return _not_covered(
            ST_DELISTING,
            as_of,
            "ST/退市风险未覆盖：缺少截至检查时间可验证的证券名称来源。",
        )

    present = _ST_DELISTING_NAME.search(security_name.name) is not None
    return HardRiskCheck(
        risk_type=ST_DELISTING,
        status=(
            RiskCheckStatus.VERIFIED_PRESENT
            if present
            else RiskCheckStatus.VERIFIED_ABSENT
        ),
        as_of=as_of,
        source_ids=(security_name.source_id,),
        summary=(
            f"证券名称“{security_name.name}”包含 ST/退市风险标识。"
            if present
            else f"证券名称“{security_name.name}”截至检查时间未包含 ST/退市风险标识。"
        ),
    )


def check_earnings_warning(
    *, ts_code: str, as_of: datetime, performance_forecasts: Iterable[VerifiedEvent],
    coverage_source_ids: Iterable[str] = (),
) -> HardRiskCheck:
    """Detect a verified pre-loss or material downward forecast revision.

    A missing/empty forecast feed cannot prove absence, so this check never
    emits ``VERIFIED_ABSENT`` without a separate, source-backed audit fact.
    """

    candidates = _eligible_events(
        performance_forecasts,
        ts_code=ts_code,
        as_of=as_of,
        kinds=_FORECAST_KINDS,
    )
    matched = tuple(
        event
        for event in candidates
        if _contains(
            f"{event.title} {event.severity or ''}",
            (*_LOSS_FORECAST_PATTERNS, *_DOWNWARD_REVISION_PATTERNS),
        )
    )
    if not matched:
        coverage = tuple(dict.fromkeys(source_id for source_id in coverage_source_ids if source_id))
        if coverage:
            return HardRiskCheck(
                risk_type=EARNINGS_WARNING,
                status=RiskCheckStatus.VERIFIED_ABSENT,
                as_of=as_of,
                source_ids=coverage,
                summary="已核查最近报告期业绩预告，未发现预亏或大幅下修。",
            )
        return _not_covered(
            EARNINGS_WARNING,
            as_of,
            "业绩预亏/大幅下修未覆盖：未取得可验证的风险事实，不能据空列表推断无风险。",
        )

    source_ids = tuple(dict.fromkeys(event.source_id for event in matched))
    return HardRiskCheck(
        risk_type=EARNINGS_WARNING,
        status=RiskCheckStatus.VERIFIED_PRESENT,
        as_of=as_of,
        source_ids=source_ids,
        summary="已验证业绩预亏或大幅下修，触发硬风险熔断。",
    )


def check_major_negative_announcement(
    *, ts_code: str, as_of: datetime, official_announcements: Iterable[VerifiedEvent],
    coverage_source_ids: Iterable[str] = (),
) -> HardRiskCheck:
    """Detect only source-backed major negative *official* announcements."""

    candidates = _eligible_events(
        official_announcements,
        ts_code=ts_code,
        as_of=as_of,
        kinds=_OFFICIAL_ANNOUNCEMENT_KINDS,
    )
    matched = tuple(
        event
        for event in candidates
        if _contains(f"{event.title} {event.severity or ''}", _MAJOR_NEGATIVE_PATTERNS)
    )
    if not matched:
        coverage = tuple(dict.fromkeys(source_id for source_id in coverage_source_ids if source_id))
        if coverage:
            return HardRiskCheck(
                risk_type=MAJOR_NEGATIVE_ANNOUNCEMENT,
                status=RiskCheckStatus.VERIFIED_ABSENT,
                as_of=as_of,
                source_ids=coverage,
                summary="已核查近期官方公告，未发现已验证重大负面公告。",
            )
        return _not_covered(
            MAJOR_NEGATIVE_ANNOUNCEMENT,
            as_of,
            "重大负面公告未覆盖：未取得可验证的官方负面公告事实，普通新闻或空列表不能证明无风险。",
        )

    source_ids = tuple(dict.fromkeys(event.source_id for event in matched))
    return HardRiskCheck(
        risk_type=MAJOR_NEGATIVE_ANNOUNCEMENT,
        status=RiskCheckStatus.VERIFIED_PRESENT,
        as_of=as_of,
        source_ids=source_ids,
        summary="已验证重大负面官方公告，触发硬风险熔断。",
    )


def build_hard_risk_snapshot(
    *,
    ts_code: str,
    as_of: datetime,
    security_name: VerifiedSecurityName | None = None,
    performance_forecasts: Iterable[VerifiedEvent] = (),
    performance_forecast_coverage_source_ids: Iterable[str] = (),
    official_announcements: Iterable[VerifiedEvent] = (),
    official_announcement_coverage_source_ids: Iterable[str] = (),
) -> RiskSnapshot:
    """Build the three P1 hard-risk checks without network or LLM calls."""

    checks = (
        check_st_delisting(as_of=as_of, security_name=security_name),
        check_earnings_warning(
            ts_code=ts_code,
            as_of=as_of,
            performance_forecasts=performance_forecasts,
            coverage_source_ids=performance_forecast_coverage_source_ids,
        ),
        check_major_negative_announcement(
            ts_code=ts_code,
            as_of=as_of,
            official_announcements=official_announcements,
            coverage_source_ids=official_announcement_coverage_source_ids,
        ),
    )
    return RiskSnapshot(ts_code=ts_code, as_of=as_of, checks=checks)
