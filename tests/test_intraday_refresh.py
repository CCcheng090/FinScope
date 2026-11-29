from datetime import date, datetime

import pandas as pd

from finscope.data.models import Security
from finscope.services.intraday_refresh import IntradayRefreshService
from finscope.storage import SQLiteRepository


class FakeAKShare:
    def stock_zh_a_hist_min_em(self, **_: object) -> pd.DataFrame:
        return pd.DataFrame([
            {"时间": "2026-07-24 09:35:00", "开盘": 76.0, "最高": 76.8, "最低": 75.9, "收盘": 76.64, "成交量": 1200.0},
            {"时间": "2026-07-24 09:40:00", "开盘": 76.64, "最高": 76.9, "最低": 76.5, "收盘": 76.7, "成交量": 900.0},
        ])


def test_explicit_intraday_refresh_normalizes_akshare_and_replaces_one_cached_session(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    repository.upsert_securities([Security(ts_code="002156.SZ", name="通富微电")])
    service = IntradayRefreshService(repository, client=FakeAKShare())

    result = service.refresh("002156.SZ", period="5", session_date=date(2026, 7, 24))

    assert result.state == "available"
    bars = repository.get_intraday_bars("002156.SZ", period="5", session_date=date(2026, 7, 24))
    assert [bar.close for bar in bars] == [76.64, 76.7]
    assert bars[0].traded_at == datetime(2026, 7, 24, 9, 35)
    assert repository.get_sources([bars[0].source_id])[0].title.startswith("AKShare 5分钟行情")


def test_intraday_provider_failure_keeps_last_good_cache_and_records_unavailable_state(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    repository.upsert_securities([Security(ts_code="002156.SZ", name="通富微电")])
    service = IntradayRefreshService(repository, client=FakeAKShare())
    service.refresh("002156.SZ", period="5", session_date=date(2026, 7, 24))

    class FailingAKShare:
        def stock_zh_a_hist_min_em(self, **_: object) -> pd.DataFrame:
            raise RuntimeError("network unavailable")

    failed = IntradayRefreshService(repository, client=FailingAKShare()).refresh(
        "002156.SZ", period="5", session_date=date(2026, 7, 24)
    )

    assert failed.state == "unavailable"
    assert failed.error_code == "provider_request_failed"
    assert len(repository.get_intraday_bars("002156.SZ", period="5", session_date=date(2026, 7, 24))) == 2


def test_intraday_refresh_falls_back_to_sina_and_uses_its_latest_real_session(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "cache.sqlite3")
    repository.upsert_securities([Security(ts_code="002156.SZ", name="通富微电")])

    class PrimaryUnavailableWithSinaFallback:
        def stock_zh_a_hist_min_em(self, **_: object) -> pd.DataFrame:
            raise ConnectionError("eastmoney disconnected")

        def stock_zh_a_minute(self, **_: object) -> pd.DataFrame:
            return pd.DataFrame([
                {"day": "2026-07-23 14:55:00", "open": 75.8, "high": 76.2, "low": 75.7, "close": 76.0, "volume": 800.0},
                {"day": "2026-07-24 09:35:00", "open": 76.0, "high": 76.8, "low": 75.9, "close": 76.64, "volume": 1200.0},
                {"day": "2026-07-24 09:40:00", "open": 76.64, "high": 76.9, "low": 76.5, "close": 76.7, "volume": 900.0},
            ])

    result = IntradayRefreshService(repository, client=PrimaryUnavailableWithSinaFallback()).refresh(
        "002156.SZ", period="5", session_date=None
    )

    assert result.state == "available"
    assert result.session_date == date(2026, 7, 24)
    bars = repository.get_intraday_bars("002156.SZ", period="5", session_date=date(2026, 7, 24))
    assert [bar.close for bar in bars] == [76.64, 76.7]
    assert repository.get_sources([bars[0].source_id])[0].title.startswith("AKShare 新浪 5分钟行情")


def test_read_only_legacy_cache_without_intraday_tables_reports_data_missing(tmp_path) -> None:
    database_path = tmp_path / "legacy.sqlite3"
    writable = SQLiteRepository(database_path)
    writable.upsert_securities([Security(ts_code="002156.SZ", name="通富微电")])
    with writable._connection() as connection:  # Simulate a database created before this feature.
        connection.execute("DROP TABLE intraday_cache_status")
        connection.execute("DROP TABLE intraday_bars")
        connection.commit()
    legacy = SQLiteRepository(database_path, read_only=True)

    assert legacy.get_intraday_bars("002156.SZ", period="5", session_date=date(2026, 7, 24)) == []
    assert legacy.get_intraday_cache_status("002156.SZ", period="5", session_date=date(2026, 7, 24)).state == "data_missing"
