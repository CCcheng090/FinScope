import pytest

from finscope.data.stock_directory import (
    StockDirectoryError,
    fetch_baostock_a_share_directory,
    fetch_public_a_share_directory,
)


class _Result:
    fields = ["code", "code_name", "ipoDate", "outDate", "type", "status"]
    error_code = "0"

    def __init__(self) -> None:
        self._rows = iter(
            [
                ["sh.600519", "贵州茅台", "", "", "1", "1"],
                ["sz.000001", "平安银行", "", "", "1", "1"],
                ["sh.000001", "上证指数", "", "", "2", "1"],
                ["sz.000002", "退市样例", "", "", "1", "0"],
            ]
        )
        self._current: list[str] | None = None

    def next(self) -> bool:
        self._current = next(self._rows, None)
        return self._current is not None

    def get_row_data(self) -> list[str]:
        assert self._current is not None
        return self._current


class _Client:
    logged_out = False

    @staticmethod
    def login():
        return type("Login", (), {"error_code": "0"})()

    @staticmethod
    def query_stock_basic():
        return _Result()

    def logout(self):
        self.logged_out = True


def test_baostock_directory_keeps_only_active_stocks() -> None:
    client = _Client()

    records = fetch_baostock_a_share_directory(client=client)

    assert [item.ts_code for item in records] == ["000001.SZ", "600519.SH"]
    assert client.logged_out is True


def test_public_directory_maps_codes_to_exchange_qualified_securities() -> None:
    records = fetch_public_a_share_directory(
        fetch_page=lambda _page: {
            "data": {
                "diff": [
                    {"f12": "000001", "f14": "平安银行"},
                    {"f12": "600519", "f14": "贵州茅台"},
                    {"f12": "830799", "f14": "艾融软件"},
                    {"f12": "900901", "f14": "云赛B股"},
                ]
            }
        }
    )

    assert [item.model_dump() for item in records] == [
        {"ts_code": "000001.SZ", "name": "平安银行"},
        {"ts_code": "600519.SH", "name": "贵州茅台"},
        {"ts_code": "830799.BJ", "name": "艾融软件"},
    ]


def test_public_directory_rejects_empty_or_invalid_payload() -> None:
    with pytest.raises(StockDirectoryError, match="未返回"):
        fetch_public_a_share_directory(fetch_page=lambda _page: {"data": {"diff": []}})
    with pytest.raises(StockDirectoryError, match="格式"):
        fetch_public_a_share_directory(fetch_page=lambda _page: {"unexpected": {}})


def test_public_directory_fetches_all_pages_before_returning() -> None:
    requested: list[int] = []

    def fetch_page(page: int):
        requested.append(page)
        if page == 1:
            return {
                "data": {
                    "total": 101,
                    "diff": [{"f12": "600519", "f14": "贵州茅台"}] * 100,
                }
            }
        return {
            "data": {
                "total": 101,
                "diff": [{"f12": "000001", "f14": "平安银行"}],
            }
        }

    records = fetch_public_a_share_directory(fetch_page=fetch_page)

    assert requested == [1, 2]
    assert [item.ts_code for item in records] == ["000001.SZ", "600519.SH"]
