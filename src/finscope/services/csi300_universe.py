"""Explicit, source-audited CSI 300 constituent directory refresh."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import json
from typing import Any

from finscope.data.models import Csi300Constituent, Security
from finscope.models import SourceReference


class Csi300UniverseError(RuntimeError):
    """Safe error raised when no complete, verified directory is available."""


@dataclass(frozen=True, slots=True)
class Csi300UniverseResult:
    constituents: tuple[Csi300Constituent, ...]
    source: SourceReference

    @property
    def securities(self) -> tuple[Security, ...]:
        return tuple(Security(ts_code=item.ts_code, name=item.name) for item in self.constituents)


def _records(frame: Any) -> list[dict[str, Any]]:
    rows = frame.to_dict("records")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError("invalid table")
    return rows


def _first(row: dict[str, Any], *keys: str) -> object:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return value
    return ""


def _ts_code(value: object, exchange: object = "", *, fallback_endpoint: bool = False) -> str | None:
    text = str(value or "").strip().upper()
    if "." in text:
        left, right = text.split(".", 1)
        if right in {"SH", "SZ"} and left.isdigit():
            digits = left.zfill(6)
            expected = _a_share_exchange(digits)
            return f"{digits}.{right}" if expected == right else None
    digits = text[:-2] if text.endswith(("SH", "SZ")) else text
    if not digits.isdigit() or len(digits) > 6:
        return None
    digits = digits.zfill(6)
    expected_suffix = _a_share_exchange(digits)
    if expected_suffix is None:
        return None
    exchange_text = str(exchange or "").strip().upper()
    if "上海" in exchange_text or exchange_text in {"SH", "SSE"}:
        suffix = "SH"
    elif "深圳" in exchange_text or exchange_text in {"SZ", "SZSE"}:
        suffix = "SZ"
    elif fallback_endpoint:
        suffix = expected_suffix
    else:
        suffix = expected_suffix
    return f"{digits}.{suffix}" if suffix == expected_suffix else None


def _a_share_exchange(digits: str) -> str | None:
    if digits.startswith("6"):
        return "SH"
    if digits.startswith(("0", "3")):
        return "SZ"
    return None


def _as_of(value: object) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    text = str(value or "").strip().replace("/", "-")
    for pattern in ("%Y-%m-%d", "%Y%m%d", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    raise ValueError("invalid directory date")


class Csi300UniverseProvider:
    """Read CSI 300 members from AKShare only during an explicit action."""

    provider_name = "AKShare"

    def __init__(self, *, akshare_module: Any | None = None) -> None:
        self._akshare = akshare_module

    def _client(self) -> Any:
        if self._akshare is not None:
            return self._akshare
        try:
            import akshare
        except Exception as error:  # pragma: no cover - environment dependent
            raise Csi300UniverseError("CSI300 constituent directory unavailable") from error
        self._akshare = akshare
        return akshare

    def fetch(self, *, checked_at: datetime | None = None) -> Csi300UniverseResult:
        now = checked_at or datetime.now()
        client = self._client()
        attempts = (
            ("index_stock_cons_csindex", lambda: client.index_stock_cons_csindex(symbol="000300")),
            ("index_stock_cons", lambda: client.index_stock_cons(symbol="000300")),
        )
        for endpoint, loader in attempts:
            try:
                members = self._normalize(_records(loader()), endpoint=endpoint, checked_at=now)
            except Exception:
                continue
            if len(members) != 300:
                continue
            snapshot_payload = json.dumps(
                [
                    [item.ts_code, item.name, item.as_of.isoformat()]
                    for item in sorted(members, key=lambda member: member.ts_code)
                ],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            snapshot_sha256 = sha256(snapshot_payload.encode("utf-8")).hexdigest()
            evidence = {
                "schema": "finscope.csi300-universe.v1",
                "provider": self.provider_name,
                "endpoint": endpoint,
                "index_code": "000300",
                "member_count": len(members),
                "snapshot_sha256": snapshot_sha256,
                "directory_date": max(item.as_of for item in members).date().isoformat(),
                "checked_at": now.isoformat(),
            }
            excerpt = json.dumps(evidence, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
            source_id = f"akshare-csi300-universe-{snapshot_sha256}"
            source = SourceReference(
                source_id=source_id, source_type="market",
                title="AKShare 沪深 300 成分股目录", published_at=now, excerpt=excerpt,
            )
            return Csi300UniverseResult(
                constituents=tuple(item.model_copy(update={"source_id": source_id}) for item in members),
                source=source,
            )
        raise Csi300UniverseError("CSI300 constituent directory unavailable")

    @staticmethod
    def _normalize(
        rows: list[dict[str, Any]], *, endpoint: str, checked_at: datetime,
    ) -> tuple[Csi300Constituent, ...]:
        del checked_at
        required = (
            {"成分券代码", "成分券名称", "日期", "交易所"}
            if endpoint == "index_stock_cons_csindex"
            else {"品种代码", "品种名称", "纳入日期"}
        )
        if len(rows) != 300 or any(not required.issubset(row) for row in rows):
            raise ValueError("incomplete CSI 300 directory")
        normalized: dict[str, Csi300Constituent] = {}
        for row in rows:
            code = _ts_code(
                _first(row, "成分券代码", "品种代码", "证券代码", "代码", "ts_code"),
                _first(row, "交易所", "交易所名称", "exchange"),
                fallback_endpoint=endpoint == "index_stock_cons",
            )
            name = str(_first(row, "成分券名称", "品种名称", "证券简称", "名称", "name")).strip()
            if code is None or not name or code in normalized:
                raise ValueError("invalid CSI 300 constituent")
            directory_date = _as_of(_first(row, "日期", "纳入日期"))
            normalized[code] = Csi300Constituent(
                ts_code=code, name=name, as_of=directory_date, source_id=f"pending-{endpoint}",
            )
        return tuple(sorted(normalized.values(), key=lambda item: item.ts_code))
