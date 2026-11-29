"""Data contracts and providers exposed without eager provider imports."""

from __future__ import annotations

from importlib import import_module
from typing import Any


_LAZY_EXPORTS = {
    "DailyBar": (".models", "DailyBar"),
    "IntradayBar": (".models", "IntradayBar"),
    "DataSnapshot": (".models", "DataSnapshot"),
    "Security": (".models", "Security"),
    "DataProvider": (".provider", "DataProvider"),
    "DemoProvider": (".demo", "DemoProvider"),
    "AKShareDataError": (".akshare", "AKShareDataError"),
    "AKShareProvider": (".akshare", "AKShareProvider"),
    "AKShareProviderError": (".akshare", "AKShareProviderError"),
    "FallbackMarketDataError": (".fallback", "FallbackMarketDataError"),
    "FallbackMarketProvider": (".fallback", "FallbackMarketProvider"),
    "StockDirectoryError": (".stock_directory", "StockDirectoryError"),
    "fetch_baostock_a_share_directory": (".stock_directory", "fetch_baostock_a_share_directory"),
    "fetch_public_a_share_directory": (".stock_directory", "fetch_public_a_share_directory"),
    "TushareCredentialError": (".tushare", "TushareCredentialError"),
    "TushareDataError": (".tushare", "TushareDataError"),
    "TushareProvider": (".tushare", "TushareProvider"),
    "TushareProviderError": (".tushare", "TushareProviderError"),
}

__all__ = list(_LAZY_EXPORTS)


def __getattr__(name: str) -> Any:
    try:
        module_name, attribute_name = _LAZY_EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(name) from exc
    value = getattr(import_module(module_name, __name__), attribute_name)
    globals()[name] = value
    return value
