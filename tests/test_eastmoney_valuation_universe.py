from __future__ import annotations

from datetime import datetime
import json

from finscope.services.eastmoney_valuation_universe import EastmoneyValuationUniverseProvider


class _Response:
    def __init__(self, payload: dict[str, object]) -> None:
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None

    def read(self) -> bytes:
        return json.dumps(self.payload).encode("utf-8")


def test_fetch_rows_paginates_and_normalizes_exchange_and_multiples() -> None:
    payloads = iter(
        [
            {
                "data": {
                    "total": 3,
                    "diff": [
                        {"f12": "600000", "f13": 1, "f9": "8.30", "f23": "0.91", "f124": 1784822400},
                        {"f12": "000001", "f13": 0, "f9": "11.2", "f23": "1.07", "f124": 1784822400},
                    ],
                }
            },
            {
                "data": {
                    "total": 3,
                    "diff": [
                        {"f12": "430047", "f13": 0, "f9": "-", "f23": "2.3", "f124": 1784822400},
                    ],
                }
            },
        ]
    )
    requested_urls: list[str] = []

    def opener(url: str, *, timeout: int):
        assert timeout == 10
        requested_urls.append(url)
        return _Response(next(payloads))

    rows = EastmoneyValuationUniverseProvider(opener=opener, page_size=2).fetch_rows(
        as_of=datetime(2026, 7, 24)
    )

    assert rows == [
        {"ts_code": "600000.SH", "trade_date": "20260724", "pe_ttm": 8.3, "pb": 0.91},
        {"ts_code": "000001.SZ", "trade_date": "20260724", "pe_ttm": 11.2, "pb": 1.07},
        {"ts_code": "430047.BJ", "trade_date": "20260724", "pe_ttm": None, "pb": 2.3},
    ]
    assert len(requested_urls) == 2
    assert "pn=1" in requested_urls[0]
    assert "pn=2" in requested_urls[1]
    assert "fields=f12%2Cf13%2Cf9%2Cf23%2Cf124" in requested_urls[0]


def test_fetch_rows_uses_payload_timestamp_and_rejects_invalid_or_missing_multiples() -> None:
    payload = {
        "data": {
            "total": 5,
            "diff": [
                {"f12": "600000", "f13": 1, "f9": "0", "f23": "nan", "f124": 1784822400},
                {"f12": "000001", "f13": 0, "f9": "-2.1", "f23": "-", "f124": 1784822400},
                {"f12": "300001", "f13": 0, "f9": "10", "f23": "0", "f124": None},
                {"f12": "688001", "f13": 1, "f9": "12", "f23": "1.5", "f124": 1784822400},
                {"f12": "999999", "f13": 9, "f9": "9", "f23": "1", "f124": 1784822400},
            ],
        }
    }

    rows = EastmoneyValuationUniverseProvider(opener=lambda *_args, **_kwargs: _Response(payload)).fetch_rows(
        as_of=datetime(2026, 7, 24)
    )

    assert rows == [
        {"ts_code": "600000.SH", "trade_date": "20260724", "pe_ttm": None, "pb": None},
        {"ts_code": "000001.SZ", "trade_date": "20260724", "pe_ttm": None, "pb": None},
        {"ts_code": "300001.SZ", "trade_date": "20260724", "pe_ttm": 10.0, "pb": None},
        {"ts_code": "688001.SH", "trade_date": "20260724", "pe_ttm": 12.0, "pb": 1.5},
    ]
