from __future__ import annotations

from datetime import datetime

from finscope.services.tencent_market_facts import TencentMarketFactsProvider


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
