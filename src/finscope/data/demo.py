"""Fully offline JSON-backed provider used by development and demonstrations."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from finscope.models import SourceReference

from .models import DailyBar, DataSnapshot, Security


class DemoProvider:
    """Read a complete snapshot from a local UTF-8 JSON file."""

    def __init__(self, snapshot: DataSnapshot) -> None:
        self._snapshot = snapshot
        self._securities = {item.ts_code: item for item in snapshot.securities}
        self._bars: dict[str, list[DailyBar]] = {
            ts_code: [] for ts_code in self._securities
        }
        for bar in snapshot.daily_bars:
            self._bars[bar.ts_code].append(bar)
        for bars in self._bars.values():
            bars.sort(key=lambda item: item.traded_at)
        self._sources = {item.source_id: item for item in snapshot.sources}
        for bar in snapshot.daily_bars:
            source = self._sources[bar.source_id]
            if not source.excerpt:
                self._sources[bar.source_id] = source.model_copy(
                    update={"excerpt": _daily_bar_excerpt(bar)}
                )

    @classmethod
    def from_json(cls, path: str | Path) -> "DemoProvider":
        """Load and validate a snapshot without making any network request."""

        json_path = Path(path)
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            snapshot = DataSnapshot.model_validate(payload)
        except (OSError, json.JSONDecodeError, ValidationError) as exc:
            raise ValueError(f"invalid demo dataset at {json_path}: {exc}") from exc
        return cls(snapshot)

    def list_securities(self) -> list[Security]:
        return list(self._securities.values())

    def get_daily_bars(
        self, ts_code: str, *, limit: int | None = None
    ) -> list[DailyBar]:
        if ts_code not in self._securities:
            raise KeyError(f"unknown security: {ts_code}")
        if limit is not None and limit < 1:
            raise ValueError("limit must be a positive integer")
        bars = self._bars[ts_code]
        return list(bars[-limit:] if limit is not None else bars)

    def get_sources(
        self, source_ids: Sequence[str] | None = None
    ) -> list[SourceReference]:
        if source_ids is None:
            return list(self._sources.values())
        missing = [source_id for source_id in source_ids if source_id not in self._sources]
        if missing:
            raise KeyError(f"unknown source IDs: {', '.join(missing)}")
        return [self._sources[source_id] for source_id in source_ids]


def _daily_bar_excerpt(bar: DailyBar) -> str:
    """Create a compact, human-verifiable OHLCV summary for demo sources."""

    return (
        f"开盘 {bar.open:g}，最高 {bar.high:g}，最低 {bar.low:g}，"
        f"收盘 {bar.close:g}，成交量 {bar.volume:g}。"
    )
