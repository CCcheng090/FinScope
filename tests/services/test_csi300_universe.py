from __future__ import annotations

from datetime import datetime
import sqlite3

import pandas as pd
import pytest

from finscope.services.csi300_universe import Csi300UniverseError, Csi300UniverseProvider
from finscope.storage import SQLiteRepository


def _primary_frame(*, count: int = 300, duplicate: bool = False) -> pd.DataFrame:
    codes = [f"{600000 + index:06d}" for index in range(count)]
    if duplicate:
        codes[-1] = codes[0]
    return pd.DataFrame({
        "成分券代码": codes,
        "成分券名称": [f"成分股{index}" for index in range(count)],
        "日期": ["2026-07-24"] * count,
        "交易所": ["上海证券交易所"] * count,
    })


class _PrimaryClient:
    def __init__(self, frame: pd.DataFrame) -> None:
        self.frame = frame
        self.calls: list[tuple[str, str]] = []

    def index_stock_cons_csindex(self, *, symbol: str) -> pd.DataFrame:
        self.calls.append(("primary", symbol))
        return self.frame

    def index_stock_cons(self, *, symbol: str) -> pd.DataFrame:
        self.calls.append(("fallback", symbol))
        raise AssertionError("primary result should have been used")


def test_provider_normalizes_csindex_members_and_returns_a_single_audit_source() -> None:
    checked_at = datetime(2026, 7, 25, 9, 30)
    client = _PrimaryClient(_primary_frame())

    result = Csi300UniverseProvider(akshare_module=client).fetch(checked_at=checked_at)

    assert len(result.constituents) == 300
    assert result.constituents[0].ts_code == "600000.SH"
    assert result.constituents[0].name == "成分股0"
    assert result.constituents[0].as_of.date().isoformat() == "2026-07-24"
    assert {item.source_id for item in result.constituents} == {result.source.source_id}
    assert result.source.source_type == "market"
    assert result.source.title == "AKShare 沪深 300 成分股目录"
    assert "index_stock_cons_csindex" in result.source.excerpt
    assert client.calls == [("primary", "000300")]


def test_provider_uses_legacy_endpoint_when_primary_endpoint_is_unavailable() -> None:
    class _FallbackClient:
        def index_stock_cons_csindex(self, *, symbol: str):
            assert symbol == "000300"
            raise RuntimeError("network details must not leak")

        def index_stock_cons(self, *, symbol: str):
            assert symbol == "000300"
            return pd.DataFrame({
                "品种代码": ["000001", *[f"{600000 + index:06d}" for index in range(299)]],
                "品种名称": [f"旧接口成分股{index}" for index in range(300)],
                "纳入日期": ["2026-07-24"] * 300,
            })

    result = Csi300UniverseProvider(akshare_module=_FallbackClient()).fetch(
        checked_at=datetime(2026, 7, 25)
    )

    assert result.constituents[0].ts_code == "000001.SZ"
    assert "index_stock_cons" in result.source.excerpt
    assert result.securities[0].ts_code == "000001.SZ"


def test_provider_rejects_incomplete_or_duplicate_directory_with_safe_error() -> None:
    client = _PrimaryClient(_primary_frame(duplicate=True))

    with pytest.raises(Csi300UniverseError, match="CSI300 constituent directory unavailable"):
        Csi300UniverseProvider(akshare_module=client).fetch(checked_at=datetime(2026, 7, 25))


def test_provider_rejects_missing_required_columns_instead_of_guessing() -> None:
    frame = _primary_frame().drop(columns=["交易所"])

    with pytest.raises(Csi300UniverseError, match="CSI300 constituent directory unavailable"):
        Csi300UniverseProvider(akshare_module=_PrimaryClient(frame)).fetch(
            checked_at=datetime(2026, 7, 25)
        )


@pytest.mark.parametrize("invalid_code", ["430001", "830001", "900001"])
def test_fallback_provider_rejects_non_shenzhen_or_shanghai_a_share_prefixes(
    invalid_code: str,
) -> None:
    class _FallbackClient:
        def index_stock_cons_csindex(self, *, symbol: str):
            raise RuntimeError("primary unavailable")

        def index_stock_cons(self, *, symbol: str):
            frame = pd.DataFrame({
                "品种代码": [invalid_code, *[f"{600000 + index:06d}" for index in range(299)]],
                "品种名称": ["非法市场", *[f"成分股{index}" for index in range(299)]],
                "纳入日期": ["2026-07-24"] * 300,
            })
            return frame

    with pytest.raises(Csi300UniverseError, match="CSI300 constituent directory unavailable"):
        Csi300UniverseProvider(akshare_module=_FallbackClient()).fetch(
            checked_at=datetime(2026, 7, 25)
        )


def test_primary_provider_rejects_exchange_and_code_family_conflict() -> None:
    frame = _primary_frame()
    frame.loc[0, "交易所"] = "深圳证券交易所"

    with pytest.raises(Csi300UniverseError, match="CSI300 constituent directory unavailable"):
        Csi300UniverseProvider(akshare_module=_PrimaryClient(frame)).fetch(
            checked_at=datetime(2026, 7, 25)
        )


def test_audit_source_identity_includes_the_normalized_member_snapshot() -> None:
    checked_at = datetime(2026, 7, 25, 9, 30)
    original = _primary_frame()
    changed = _primary_frame()
    changed.loc[0, "成分券名称"] = "名称发生变化"

    first = Csi300UniverseProvider(akshare_module=_PrimaryClient(original)).fetch(
        checked_at=checked_at
    )
    second = Csi300UniverseProvider(akshare_module=_PrimaryClient(changed)).fetch(
        checked_at=checked_at
    )

    assert first.source.source_id != second.source.source_id
    assert "snapshot_sha256" in first.source.excerpt


def test_repository_replaces_only_complete_directory_and_keeps_previous_directory_on_invalid_input(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "csi300.sqlite3")
    result = Csi300UniverseProvider(akshare_module=_PrimaryClient(_primary_frame())).fetch(
        checked_at=datetime(2026, 7, 25, 9, 30)
    )

    repository.replace_csi300_constituents(
        result.constituents, source=result.source, synced_at=datetime(2026, 7, 25, 9, 31)
    )

    assert len(repository.list_csi300_constituents()) == 300
    assert repository.get_csi300_universe_status().state == "available"
    assert repository.get_sources([result.source.source_id])[0].title == "AKShare 沪深 300 成分股目录"

    with pytest.raises(ValueError, match="exactly 300"):
        repository.replace_csi300_constituents(
            result.constituents[:-1], source=result.source, synced_at=datetime(2026, 7, 25, 10, 0)
        )

    assert [item.ts_code for item in repository.list_csi300_constituents()] == [
        item.ts_code for item in result.constituents
    ]


def test_repository_records_safe_failure_without_erasing_last_valid_directory(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "csi300.sqlite3")
    result = Csi300UniverseProvider(akshare_module=_PrimaryClient(_primary_frame())).fetch(
        checked_at=datetime(2026, 7, 25)
    )
    repository.replace_csi300_constituents(result.constituents, source=result.source, synced_at=datetime(2026, 7, 25))

    repository.record_csi300_universe_failure(
        error_code="provider request with secret=https://example.invalid",
        checked_at=datetime(2026, 7, 26),
    )

    status = repository.get_csi300_universe_status()
    assert status.state == "unavailable"
    assert status.error_code == "provider_request_failed"
    assert len(repository.list_csi300_constituents()) == 300


def test_read_only_legacy_database_reports_missing_csi300_directory(tmp_path) -> None:
    database_path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database_path) as connection:
        connection.execute("CREATE TABLE legacy_marker (id INTEGER PRIMARY KEY)")

    repository = SQLiteRepository(database_path, read_only=True)

    assert repository.list_csi300_constituents() == []
    status = repository.get_csi300_universe_status()
    assert status.state == "data_missing"
    assert status.member_count == 0


def test_directory_replace_rolls_back_when_insertion_fails(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "rollback.sqlite3")
    first = Csi300UniverseProvider(akshare_module=_PrimaryClient(_primary_frame())).fetch(
        checked_at=datetime(2026, 7, 25)
    )
    repository.replace_csi300_constituents(
        first.constituents, source=first.source, synced_at=datetime(2026, 7, 25)
    )
    replacement_frame = _primary_frame()
    replacement_frame["成分券代码"] = [f"{601000 + index:06d}" for index in range(300)]
    replacement = Csi300UniverseProvider(
        akshare_module=_PrimaryClient(replacement_frame)
    ).fetch(checked_at=datetime(2026, 7, 26))
    with repository._connection() as connection:
        connection.execute(
            """CREATE TRIGGER abort_csi300_replace BEFORE INSERT ON csi300_constituents
            WHEN NEW.ts_code = '601100.SH' BEGIN SELECT RAISE(ABORT, 'forced rollback'); END"""
        )
        connection.commit()

    with pytest.raises(sqlite3.IntegrityError, match="forced rollback"):
        repository.replace_csi300_constituents(
            replacement.constituents,
            source=replacement.source,
            synced_at=datetime(2026, 7, 26),
        )

    assert [item.ts_code for item in repository.list_csi300_constituents()] == [
        item.ts_code for item in first.constituents
    ]
    assert repository.get_csi300_universe_status().source_id == first.source.source_id
