from __future__ import annotations

from datetime import datetime
import json

from finscope.services.tencent_market_facts import (
    TencentMarketFactsProvider,
    tencent_symbol_for,
)


class _Response:
    def __init__(self, payload: bytes) -> None:
        self.payload = payload

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def read(self) -> bytes:
        return self.payload


def test_tencent_preserves_negative_pe_for_truthful_display(monkeypatch) -> None:
    fields = [""] * 54
    fields[39] = "-410.67"
    fields[46] = "7.12"
    fields[53] = "-200.51"
    payload = f'v_sz002354="{"~".join(fields)}";'.encode("gbk")
    monkeypatch.setattr(
        "finscope.services.tencent_market_facts.urlopen",
        lambda *_args, **_kwargs: _Response(payload),
    )

    facts = TencentMarketFactsProvider().fetch_valuation(
        "002354.SZ", checked_at=datetime(2026, 7, 27, 9, 30)
    )

    assert facts.valuation is not None
    assert facts.valuation.pe_ttm is None
    assert facts.valuation.pe_dynamic == -410.67
    assert facts.valuation.pe_static == -200.51
    assert facts.valuation.pb_mrq == 7.12


def test_tencent_quote_can_supply_auditable_security_name(monkeypatch) -> None:
    fields = [""] * 54
    fields[1] = "天娱数科"
    fields[2] = "002354"
    fields[39] = "-410.67"
    fields[46] = "7.12"
    fields[53] = "-200.51"
    payload = f'v_sz002354="{"~".join(fields)}";'.encode("gbk")
    monkeypatch.setattr(
        "finscope.services.tencent_market_facts.urlopen",
        lambda *_args, **_kwargs: _Response(payload),
    )

    facts = TencentMarketFactsProvider().fetch_security_name(
        "002354.SZ", checked_at=datetime(2026, 7, 27, 9, 30)
    )

    assert facts.security_name is not None
    assert facts.security_name.name == "天娱数科"
    assert facts.status.availability.value == "available"
    assert facts.status.source_ids == (facts.security_name.source_id,)


def test_tencent_symbol_mapping_handles_bse_and_explicit_index_prefixes() -> None:
    assert tencent_symbol_for("600519.SH") == "sh600519"
    assert tencent_symbol_for("000001.SZ") == "sz000001"
    assert tencent_symbol_for("830799.BJ") == "bj830799"
    # Index prefix disambiguation: 000001/000300/000688/000852 must map to sh, not sz
    assert tencent_symbol_for("000001.SH", is_index=True) == "sh000001"
    assert tencent_symbol_for("000001", is_index=True) == "sh000001"
    assert tencent_symbol_for("000300", is_index=True) == "sh000300"
    assert tencent_symbol_for("000688", is_index=True) == "sh000688"
    assert tencent_symbol_for("000852", is_index=True) == "sh000852"
    assert tencent_symbol_for("399006", is_index=True) == "sz399006"
    assert tencent_symbol_for("899050", is_index=True) == "bj899050"


def test_tencent_daily_bars_falls_back_from_web_ifzq_waf_to_proxy_domain(monkeypatch) -> None:
    called_urls: list[str] = []
    kline_payload = json.dumps(
        {
            "code": 0,
            "data": {
                "sh600519": {
                    "qfqday": [
                        ["2026-12-08", "1500.0", "1510.0", "1520.0", "1495.0", "20000"],
                        ["2026-12-09", "1512.0", "1525.0", "1530.0", "1508.0", "22000"],
                    ]
                }
            },
        }
    ).encode("utf-8")

    def fake_urlopen(req, timeout=10):
        url = getattr(req, "full_url", str(req))
        called_urls.append(url)
        if "web.ifzq.gtimg.cn" in url:
            raise RuntimeError("HTTP 501 WAF blocked")
        return _Response(kline_payload)

    monkeypatch.setattr("finscope.services.tencent_market_facts.urlopen", fake_urlopen)

    res = TencentMarketFactsProvider().fetch_daily_bars(
        "600519.SH", count=30, checked_at=datetime(2026, 12, 10, 9, 30),
    )

    assert len(called_urls) == 2
    assert "web.ifzq.gtimg.cn" in called_urls[0]
    assert "proxy.finance.qq.com/ifzqgtimg" in called_urls[1]
    assert len(res.bars) == 2
    assert res.bars[-1].close == 1525.0
    assert res.bars[-1].high == 1530.0
    assert res.bars[-1].low == 1508.0
    assert len(res.sources) == 2
    assert res.availability.value == "available"
    assert res.endpoint == "proxy.finance.qq.com/ifzqgtimg"


def test_tencent_daily_bars_returns_unavailable_when_both_domains_fail(monkeypatch) -> None:
    monkeypatch.setattr(
        "finscope.services.tencent_market_facts.urlopen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("network down")),
    )

    res = TencentMarketFactsProvider().fetch_daily_bars(
        "600519.SH", checked_at=datetime(2026, 12, 10, 9, 30),
    )

    assert res.bars == ()
    assert res.sources == ()
    assert res.availability.value == "unavailable"
