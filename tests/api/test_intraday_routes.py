from datetime import date, datetime

from finscope.data.models import IntradayBar, Security
from finscope.models import SourceReference
from finscope.services.actions import ActionOutcome


CODE = "002156.SZ"
DAY = date(2026, 7, 24)


def _seed_intraday(repository) -> None:
    repository.upsert_securities([Security(ts_code=CODE, name="通富微电")])
    repository.upsert_sources([SourceReference(
        source_id="intraday-source", source_type="market", title="AKShare 5分钟行情",
        published_at=datetime(2026, 7, 24, 9, 35), excerpt="已缓存分时",
    )])
    repository.replace_intraday_bars([IntradayBar(
        ts_code=CODE, period="5", traded_at=datetime(2026, 7, 24, 9, 35),
        open=76.0, high=76.8, low=75.9, close=76.64, volume=1200, source_id="intraday-source",
    )], checked_at=datetime(2026, 7, 24, 15, 1))


def test_intraday_get_reads_only_cached_sqlite_bars(api_client, api_repository) -> None:
    _seed_intraday(api_repository)

    response = api_client.get(f"/api/v1/stocks/{CODE}/intraday-bars", params={"period": "5", "session_date": DAY.isoformat()})

    assert response.status_code == 200
    assert response.json()["data"] == {
        "ts_code": CODE, "period": "5", "session_date": DAY.isoformat(), "state": "可用",
        "checked_at": "2026-07-24T15:01:00", "as_of": "2026-07-24T09:35:00", "error_code": None,
        "bars": [{"traded_at": "2026-07-24T09:35:00", "open": 76.0, "high": 76.8, "low": 75.9,
                  "close": 76.64, "volume": 1200.0, "source_id": "intraday-source"}],
    }


def test_intraday_get_without_a_date_uses_the_latest_cached_session(api_client, api_repository) -> None:
    _seed_intraday(api_repository)

    response = api_client.get(f"/api/v1/stocks/{CODE}/intraday-bars", params={"period": "5"})

    assert response.status_code == 200
    assert response.json()["data"]["session_date"] == DAY.isoformat()
    assert response.json()["data"]["state"] == "可用"
    assert len(response.json()["data"]["bars"]) == 1


def test_intraday_refresh_is_only_dispatched_by_the_explicit_post(api_client, api_repository) -> None:
    api_repository.upsert_securities([Security(ts_code=CODE, name="通富微电")])

    class FakeActions:
        def refresh_intraday(self, ts_code: str, *, period: str, session_date: date | None) -> ActionOutcome:
            assert (ts_code, period, session_date) == (CODE, "5", DAY)
            return ActionOutcome("intraday_refresh", "succeeded", details={"bars_written": 48})

    api_client.app.state.action_service = FakeActions()
    response = api_client.post(f"/api/v1/stocks/{CODE}/intraday-bars/refresh", params={"period": "5", "session_date": DAY.isoformat()})

    assert response.status_code == 200
    assert response.json()["data"] == {"operation": "intraday_refresh", "status": "succeeded", "error_code": None, "details": {"bars_written": 48}}
