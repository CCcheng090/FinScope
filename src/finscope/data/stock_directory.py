"""Public, no-token fallback for refreshing the searchable A-share directory."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Mapping
from typing import Any

import requests

from .models import Security


class StockDirectoryError(RuntimeError):
    """Raised when a stock-directory refresh cannot produce usable records."""


def fetch_baostock_a_share_directory(*, client: Any | None = None) -> list[Security]:
    """Return active Shanghai/Shenzhen stocks from Baostock without a token."""

    if client is None:
        try:
            import baostock as client  # type: ignore[no-redef]
        except ImportError as exc:
            raise StockDirectoryError("Baostock 未安装") from exc

    logged_in = False
    try:
        login = client.login()
        if str(login.error_code) != "0":
            raise StockDirectoryError("Baostock 登录失败")
        logged_in = True
        result = client.query_stock_basic()
        if str(result.error_code) != "0":
            raise StockDirectoryError("Baostock 股票目录查询失败")

        securities: dict[str, Security] = {}
        fields = list(result.fields)
        while result.next():
            row = dict(zip(fields, result.get_row_data()))
            if row.get("type") != "1" or row.get("status") != "1":
                continue
            raw_code = str(row.get("code", "")).strip().lower()
            name = str(row.get("code_name", "")).strip()
            if raw_code.startswith("sh."):
                exchange = "SH"
            elif raw_code.startswith("sz."):
                exchange = "SZ"
            else:
                continue
            digits = raw_code[3:]
            if len(digits) != 6 or not digits.isdigit() or not name:
                continue
            security = Security(ts_code=f"{digits}.{exchange}", name=name)
            securities[security.ts_code] = security
        if not securities:
            raise StockDirectoryError("Baostock 未返回在市股票")
        return sorted(securities.values(), key=lambda item: item.ts_code)
    except StockDirectoryError:
        raise
    except Exception as exc:
        raise StockDirectoryError("Baostock 股票目录请求失败") from exc
    finally:
        if logged_in:
            try:
                client.logout()
            except Exception:
                pass


_EASTMONEY_ENDPOINT = "https://82.push2.eastmoney.com/api/qt/clist/get"
_EASTMONEY_PARAMS = {
    "pn": "1",
    "pz": "10000",
    "po": "1",
    "np": "1",
    "fltt": "2",
    "invt": "2",
    "fid": "f3",
    # Shenzhen main/ChiNext, Shanghai main/STAR and Beijing A shares.
    "fs": "m:0+t:6,m:0+t:80,m:0+t:81,m:1+t:2,m:1+t:23",
    "fields": "f12,f14",
}


def fetch_public_a_share_directory(
    *, fetch_page: Callable[[int], Mapping[str, Any]] | None = None
) -> list[Security]:
    """Return active A-share code/name records from a public market directory."""

    securities: dict[str, Security] = {}
    page = 1
    fetched_rows = 0
    total_rows: int | None = None
    session = requests.Session() if fetch_page is None else None
    try:
        while page <= 100:
            payload = (
                fetch_page(page)
                if fetch_page is not None
                else _fetch_eastmoney_payload(page=page, session=session)
            )
            try:
                data = payload["data"]
                rows = data["diff"]
                total_rows = int(data.get("total") or 0)
            except (KeyError, TypeError, ValueError) as exc:
                raise StockDirectoryError("公开股票目录返回格式无效") from exc
            if not isinstance(rows, list):
                raise StockDirectoryError("公开股票目录返回格式无效")
            fetched_rows += len(rows)
            _add_rows(securities, rows)
            if not rows or (total_rows and fetched_rows >= total_rows) or len(rows) < 100:
                break
            page += 1
            if fetch_page is None:
                time.sleep(0.08)
        else:
            raise StockDirectoryError("公开股票目录分页数量异常")
    finally:
        if session is not None:
            session.close()
    if not securities:
        raise StockDirectoryError("公开股票目录未返回可用 A 股记录")
    return sorted(securities.values(), key=lambda item: item.ts_code)


def _add_rows(securities: dict[str, Security], rows: list[Mapping[str, Any]]) -> None:
    for row in rows:
        try:
            digits = str(row["f12"]).strip()
            name = str(row["f14"]).strip()
            if len(digits) != 6 or not digits.isdigit() or not name:
                continue
            exchange = _exchange_for(digits)
            security = Security(ts_code=f"{digits}.{exchange}", name=name)
        except (KeyError, TypeError, ValueError):
            # B shares and other products are returned by some public pages.
            continue
        securities[security.ts_code] = security


def _exchange_for(digits: str) -> str:
    if digits[0] in {"0", "1", "2", "3"}:
        return "SZ"
    if digits[0] in {"5", "6"}:
        return "SH"
    if digits[0] in {"4", "8"}:
        return "BJ"
    raise ValueError("unsupported A-share code")


def _fetch_eastmoney_payload(
    *, page: int, session: requests.Session | None = None
) -> Mapping[str, Any]:
    params = dict(_EASTMONEY_PARAMS)
    params["pn"] = str(page)
    client = session or requests
    for attempt in range(3):
        try:
            response = client.get(
                _EASTMONEY_ENDPOINT,
                params=params,
                headers={
                    "User-Agent": "Mozilla/5.0 FinScope/0.3",
                    "Referer": "https://quote.eastmoney.com/",
                },
                timeout=15,
            )
            response.raise_for_status()
            return json.loads(response.text)
        except (requests.RequestException, ValueError) as exc:
            if attempt == 2:
                raise StockDirectoryError("公开股票目录请求失败") from exc
            time.sleep(0.6 * (attempt + 1))
    raise AssertionError("unreachable")
