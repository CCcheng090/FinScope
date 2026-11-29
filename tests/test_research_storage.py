from __future__ import annotations

from datetime import datetime, timedelta

from finscope.data import DailyBar
from finscope.models import SourceReference
from finscope.research import FinancialSnapshot, IndustryKind, IndustryProfile, ValuationSnapshot, VerifiedEvent, build_scorecard
from finscope.storage import SQLiteRepository


def make_scorecard():
    now = datetime(2026, 7, 24)
    bars = [
        DailyBar(
            ts_code="000001.SZ", traded_at=now - timedelta(days=59 - item),
            open=10 + item / 10, high=10.2 + item / 10, low=9.9 + item / 10,
            close=10.1 + item / 10, volume=1000 + item, source_id=f"market-{item}",
        )
        for item in range(60)
    ]
    snapshot = FinancialSnapshot(
        report_period_end=datetime(2026, 3, 31), published_at=datetime(2026, 4, 30),
        source_id="financial-1", revenue_yoy=12, net_profit_yoy=11, roe=10,
        operating_cashflow=1, debt_to_asset=45,
    )
    return build_scorecard(
        ts_code="000001.SZ", as_of=now, industry_kind=IndustryKind.NON_FINANCIAL,
        bars=bars, financial_snapshot=snapshot,
        valuation_snapshot=ValuationSnapshot(
            ts_code="000001.SZ", as_of=now, source_ids=("valuation-1",), pe_ttm=20, pb=4,
            industry_pe_percentile=0.3, industry_pb_percentile=0.3,
        ),
        verified_events=[VerifiedEvent(
            event_id="event-1", ts_code="000001.SZ", kind="official_announcement",
            title="已验证公告", occurred_at=now, source_id="event-1", severity="neutral",
            deterministic_impact="neutral", impact_rule_version="announcement-impact-v1",
        )],
    ), snapshot


def test_research_snapshots_scorecards_and_notifications_persist(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "research.sqlite3")
    card, snapshot = make_scorecard()
    profile = IndustryProfile(
        ts_code="000001.SZ", industry_name="食品饮料", industry_kind=IndustryKind.NON_FINANCIAL,
        source_id="industry-1", updated_at=card.as_of,
    )

    repository.upsert_sources([
        SourceReference(
            source_id=source_id,
            source_type="demo",
            title=source_id,
            published_at=card.as_of,
        )
        for source_id in (*card.source_ids, profile.source_id)
    ])
    repository.save_financial_snapshot(card.ts_code, snapshot)
    repository.save_industry_profile(profile)
    assert repository.save_scorecards([card]) == 1
    notification = repository.add_notification(
        ts_code=card.ts_code, category="new_candidate", title="新增候选", body="可生成深度研究简报",
    )

    assert repository.get_financial_snapshot(card.ts_code) == snapshot
    assert repository.get_industry_profile(card.ts_code) == profile
    assert repository.list_latest_scorecards() == [card]
    assert repository.list_notifications(unread_only=True) == [notification]
    repository.mark_notification_read(notification.notification_id)
    assert repository.list_notifications(unread_only=True) == []
