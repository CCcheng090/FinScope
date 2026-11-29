from __future__ import annotations

from datetime import datetime

from finscope.config import Settings
from finscope.research import FactAvailability
from finscope.services.actions import ActionService
from finscope.storage import SQLiteRepository


class Frame:
    def __init__(self, rows):
        self.rows = rows

    def to_dict(self, orient):
        assert orient == "records"
        return self.rows


class IndustryClient:
    def __init__(self):
        self.calls = []

    def stock_basic(self, **kwargs):
        self.calls.append(kwargs)
        return Frame([
            {"ts_code": "600519.SH", "industry": "白酒"},
            *[{"ts_code": f"{index:06d}.SZ", "industry": "白酒"} for index in range(1, 11)],
            {"ts_code": "300001.SZ", "industry": "软件服务"},
        ])


def test_manual_peer_industry_preparation_populates_a_bounded_verified_universe(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "peer-industries.sqlite3")
    checked_at = datetime(2026, 7, 26, 10, 0)
    client = IndustryClient()

    status = ActionService(
        repository, Settings(database_path=tmp_path / "peer-industries.sqlite3", tushare_token="configured")
    )._prepare_tushare_peer_industries("600519.SH", client=client, checked_at=checked_at)

    assert status.availability is FactAvailability.AVAILABLE
    profiles = repository.list_verified_peer_industry_profiles()
    assert len(profiles) == 11
    assert {profile.industry_name for profile in profiles} == {"白酒"}
    assert client.calls == [{"exchange": "", "list_status": "L", "fields": "ts_code,industry"}]
    assert status.endpoint == "stock_basic_peer_universe"


def test_peer_industry_preparation_records_safe_unavailable_status_without_profiles(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "peer-industries.sqlite3")

    class FailingClient:
        def stock_basic(self, **_kwargs):
            raise RuntimeError("provider details must stay private")

    status = ActionService(
        repository, Settings(database_path=tmp_path / "peer-industries.sqlite3", tushare_token="configured")
    )._prepare_tushare_peer_industries("600519.SH", client=FailingClient(), checked_at=datetime(2026, 7, 26))

    assert status.availability is FactAvailability.UNAVAILABLE
    assert status.error_code == "request_failed"
    assert repository.list_verified_industry_profiles() == []
