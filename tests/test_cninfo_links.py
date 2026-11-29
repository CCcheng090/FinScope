from __future__ import annotations

from datetime import datetime
from io import BytesIO

from finscope.services.cninfo_links import CNINFO_STATIC, unique_cninfo_url


class _Response:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args) -> None:
        return None

    def read(self) -> bytes:
        return self._payload


def test_unique_cninfo_url_returns_static_pdf_only_for_one_same_stock_day_title_match(monkeypatch) -> None:
    import json
    import finscope.services.cninfo_links as links

    payload = {
        "announcements": [
            {
                "secCode": "002354",
                "announcementTitle": "天娱数科：2026年半年度报告",
                "adjunctUrl": "finalpage/2026-07-27/1225442155.PDF",
            }
        ]
    }
    monkeypatch.setattr(links, "urlopen", lambda *_args, **_kwargs: _Response(json.dumps(payload).encode()))

    assert unique_cninfo_url(
        "002354.SZ", "天娱数科", datetime(2026, 7, 27), "天娱数科：2026年半年度报告"
    ) == CNINFO_STATIC + "finalpage/2026-07-27/1225442155.PDF"


def test_unique_cninfo_url_rejects_ambiguous_or_nonmatching_results(monkeypatch) -> None:
    import json
    import finscope.services.cninfo_links as links

    payload = {
        "announcements": [
            {
                "secCode": "002354",
                "announcementTitle": "天娱数科：2026年半年度报告",
                "adjunctUrl": "finalpage/a.PDF",
            },
            {
                "secCode": "002354",
                "announcementTitle": "天娱数科：2026年半年度报告",
                "adjunctUrl": "finalpage/b.PDF",
            },
        ]
    }
    monkeypatch.setattr(links, "urlopen", lambda *_args, **_kwargs: _Response(json.dumps(payload).encode()))

    assert unique_cninfo_url(
        "002354.SZ", "天娱数科", datetime(2026, 7, 27), "天娱数科：2026年半年度报告"
    ) is None


def test_unique_cninfo_url_returns_none_when_cninfo_request_fails(monkeypatch) -> None:
    import finscope.services.cninfo_links as links

    monkeypatch.setattr(links, "urlopen", lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("offline")))

    assert unique_cninfo_url(
        "002354.SZ", "天娱数科", datetime(2026, 7, 27), "天娱数科：2026年半年度报告"
    ) is None
