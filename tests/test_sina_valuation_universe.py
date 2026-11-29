from __future__ import annotations

import json
from datetime import datetime

from finscope.services.sina_valuation_universe import SinaValuationUniverseProvider


class _Response:
    def __init__(self, payload): self.payload = payload
    def read(self): return json.dumps(self.payload).encode("utf-8")
    def __enter__(self): return self
    def __exit__(self, *_args): return False


def test_sina_universe_normalizes_a_share_codes_and_keeps_only_positive_multiples() -> None:
    calls: list[str] = []
    pages = [
        [
            {"symbol": "sz002156", "per": "80.41", "pb": "7.49"},
            {"symbol": "sh600584", "per": "-", "pb": "5.19"},
            {"symbol": "bad", "per": "10", "pb": "2"},
        ],
        [],
    ]
    def opener(url, timeout):
        calls.append(url)
        return _Response(pages[len(calls) - 1])

    rows = SinaValuationUniverseProvider(opener=opener, page_size=3).fetch_rows(
        as_of=datetime(2026, 7, 24, 15, 0),
    )

    assert [row["ts_code"] for row in rows] == ["002156.SZ", "600584.SH"]
    assert rows[0] == {"ts_code": "002156.SZ", "trade_date": "20260724", "pe_ttm": 80.41, "pb": 7.49}
    assert rows[1]["pe_ttm"] is None
    assert rows[1]["pb"] == 5.19
    assert len(calls) == 2
