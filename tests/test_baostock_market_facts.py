from datetime import datetime

from finscope.research import FactAvailability
from finscope.services.baostock_market_facts import BaostockMarketFactsProvider


class _Login:
    error_code = "0"


class _Result:
    error_code = "0"
    fields = ["updateDate", "code", "code_name", "industry", "industryClassification"]

    def __init__(self, rows):
        self._rows = iter(rows)
        self._current = None

    def next(self):
        try:
            self._current = next(self._rows)
            return True
        except StopIteration:
            return False

    def get_row_data(self):
        return self._current


class _Client:
    def __init__(self):
        self.calls = []

    def login(self):
        self.calls.append("login")
        return _Login()

    def query_stock_industry(self):
        self.calls.append("query_stock_industry")
        return _Result([
            ["2026-07-20", "sz.300308", "中际旭创", "C39计算机、通信和其他电子设备制造业", "证监会行业分类"],
            ["2026-07-20", "sh.600519", "贵州茅台", "C15酒、饮料和精制茶制造业", "证监会行业分类"],
        ])

    def logout(self):
        self.calls.append("logout")


def test_baostock_batch_industry_lookup_maps_requested_a_share_codes_once() -> None:
    client = _Client()
    checked_at = datetime(2026, 7, 26, 19, 0)

    results = BaostockMarketFactsProvider(client=client).fetch_industries(
        ("300308.SZ", "600519.SH", "000001.SZ"), checked_at=checked_at,
    )

    assert client.calls == ["login", "query_stock_industry", "logout"]
    assert results["300308.SZ"].industry is not None
    assert results["300308.SZ"].industry.industry_name == "C39计算机、通信和其他电子设备制造业"
    assert results["300308.SZ"].statuses[0].availability is FactAvailability.AVAILABLE
    assert results["000001.SZ"].industry is None
    assert results["000001.SZ"].statuses[0].availability is FactAvailability.EMPTY


def test_baostock_full_industry_directory_returns_every_source_backed_row() -> None:
    client = _Client()
    checked_at = datetime(2026, 7, 27, 9, 0)

    results = BaostockMarketFactsProvider(client=client).fetch_all_industries(checked_at=checked_at)

    assert client.calls == ["login", "query_stock_industry", "logout"]
    assert set(results) == {"300308.SZ", "600519.SH"}
    assert results["300308.SZ"].industry is not None
    assert results["300308.SZ"].industry.industry_name == "C39计算机、通信和其他电子设备制造业"
    assert results["300308.SZ"].statuses[0].availability is FactAvailability.AVAILABLE
    assert "行业目录" in results["300308.SZ"].sources[0].title
