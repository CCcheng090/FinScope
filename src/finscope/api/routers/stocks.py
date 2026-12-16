"""Local stock lookup and cache workbench routes."""

import re
from datetime import date
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query

from finscope.api.deps import get_current_user, get_repository, get_settings
from finscope.api.schemas.common import ApiEnvelope
from finscope.api.schemas.stocks import (
    DailyBarSeriesDTO,
    HotStocksDTO,
    IntradayBarSeriesDTO,
    ScreenerPageDTO,
    StockListDTO,
    StockSearchItemDTO,
    WatchlistCreateDTO,
    WorkbenchDTO,
)
from finscope.config import Settings
from finscope.services.actions import ActionService
from finscope.services.auth import CurrentUser
from finscope.services.read_models import (
    daily_bar_series,
    hot_stocks_view,
    screener_page,
    search_stocks,
    workbench,
)
from finscope.storage import DEFAULT_LOCAL_USER_ID, SQLiteRepository
from finscope.watchlist import WatchlistEntry

router = APIRouter(prefix="/stocks", tags=["stocks"])
_TS_CODE = re.compile(r"^\d{6}\.(?:SH|SZ|BJ)$")


def _canonical_ts_code(value: str) -> str:
    normalized = value.upper()
    if not _TS_CODE.fullmatch(normalized):
        raise HTTPException(status_code=422)
    return normalized


def initialize_soft_risk_cache(
    repository: SQLiteRepository,
    settings: Settings,
    ts_code: str,
    name: str,
    *,
    user_id: str = DEFAULT_LOCAL_USER_ID,
) -> None:
    """Initialize only soft-risk cache facts after an explicit add action."""

    try:
        ActionService(repository, settings, user_id=user_id)._refresh_soft_risk_facts(ts_code)
    except Exception:
        repository.add_notification(
            ts_code=ts_code,
            category="soft_risk",
            title="软风险数据初始化未完成",
            body=f"{name}（{ts_code}）已加入自选池；股权质押、股东变动和限售解禁数据暂未初始化完成。",
            user_id=user_id,
        )
        return
    repository.add_notification(
        ts_code=ts_code,
        category="soft_risk",
        title="软风险数据已完成初始化",
        body=f"{name}（{ts_code}）的股权质押、股东变动和限售解禁数据已完成核查，请在研究工作台查看覆盖状态。",
        user_id=user_id,
    )


@router.get("", response_model=ApiEnvelope[StockListDTO])
def get_stocks(
    query: str = Query(default="", max_length=80),
    enabled: bool | None = None,
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[StockListDTO]:
    return ApiEnvelope[StockListDTO](
        data={"items": search_stocks(repository, query=query, enabled=enabled, user_id=user.user_id)}
    )


@router.get("/screener", response_model=ApiEnvelope[ScreenerPageDTO])
def get_stock_screener(
    scope: Literal["all", "watchlist", "csi300", "high_score", "risk", "hot"] = Query(default="all"),
    q: str = Query(default="", max_length=80),
    industry: str | None = Query(default=None, max_length=80),
    rating: str | None = Query(default=None, max_length=32),
    min_score: float | None = Query(default=None, ge=0, le=100),
    exclude_hard_risk: bool = Query(default=False),
    sort: Literal["score_desc", "change_desc", "amount_desc", "hot_asc", "coverage_desc"] = Query(default="score_desc"),
    style: Literal["balanced", "momentum", "value"] = Query(default="balanced"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ScreenerPageDTO]:
    """Read-only paginated full-market screener served directly from cache."""

    return ApiEnvelope[ScreenerPageDTO](
        data=screener_page(
            repository,
            scope=scope,
            query=q,
            industry=industry,
            rating=rating,
            min_score=min_score,
            exclude_hard_risk=exclude_hard_risk,
            sort=sort,
            style=style,
            page=page,
            page_size=page_size,
            user_id=user.user_id,
        )
    )


@router.get("/hot", response_model=ApiEnvelope[HotStocksDTO])
def get_hot_stocks(
    limit: int = Query(default=20, ge=1, le=50),
    _: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[HotStocksDTO]:
    """Read-only popular/active stocks strip served from local cache."""

    return ApiEnvelope[HotStocksDTO](data=hot_stocks_view(repository, limit=limit))


@router.post("/watchlist", response_model=ApiEnvelope[StockSearchItemDTO])
def add_watchlist_entry(
    payload: WatchlistCreateDTO,
    background_tasks: BackgroundTasks,
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
    settings: Settings = Depends(get_settings),
) -> ApiEnvelope[StockSearchItemDTO]:
    """Add a user-selected stock and initialize only its soft-risk cache."""

    ts_code = _canonical_ts_code(payload.ts_code)
    known = {item["ts_code"]: item for item in search_stocks(repository, query=ts_code, user_id=user.user_id)}
    if ts_code not in known:
        raise HTTPException(status_code=404)
    entry = repository.upsert_watchlist_entry(
        WatchlistEntry(ts_code=ts_code, name=payload.name, enabled=True),
        user_id=user.user_id,
    )
    if user.user_id == DEFAULT_LOCAL_USER_ID:
        repository.sync_screener_watchlist_flag(entry.ts_code, True)
        background_tasks.add_task(
            initialize_soft_risk_cache,
            repository,
            settings,
            entry.ts_code,
            entry.name,
        )
    else:
        background_tasks.add_task(
            initialize_soft_risk_cache,
            repository,
            settings,
            entry.ts_code,
            entry.name,
            user_id=user.user_id,
        )
    return ApiEnvelope[StockSearchItemDTO](data={"ts_code": entry.ts_code, "name": entry.name, "enabled": entry.enabled})


@router.delete("/{ts_code}/watchlist", response_model=ApiEnvelope[StockSearchItemDTO])
def remove_watchlist_entry(
    ts_code: str,
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[StockSearchItemDTO]:
    """Disable a pool entry without deleting cached bars, scorecards or briefs."""

    code = _canonical_ts_code(ts_code)
    try:
        entry = repository.get_watchlist_entry(code, user_id=user.user_id)
    except KeyError as exc:
        raise HTTPException(status_code=404) from exc
    disabled = repository.upsert_watchlist_entry(
        WatchlistEntry(ts_code=entry.ts_code, name=entry.name, enabled=False),
        user_id=user.user_id,
    )
    if user.user_id == DEFAULT_LOCAL_USER_ID:
        repository.sync_screener_watchlist_flag(disabled.ts_code, False)
    return ApiEnvelope[StockSearchItemDTO](data={"ts_code": disabled.ts_code, "name": disabled.name, "enabled": disabled.enabled})


@router.get("/{ts_code}/workbench", response_model=ApiEnvelope[WorkbenchDTO])
def get_workbench(
    ts_code: str,
    user: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[WorkbenchDTO]:
    try:
        return ApiEnvelope[WorkbenchDTO](
            data=workbench(repository, _canonical_ts_code(ts_code), user_id=user.user_id)
        )
    except KeyError as exc:
        raise HTTPException(status_code=404) from exc


@router.get("/{ts_code}/daily-bars", response_model=ApiEnvelope[DailyBarSeriesDTO])
def get_daily_bars(
    ts_code: str,
    range_name: Literal["1m", "3m", "6m", "1y", "all"] = Query(default="3m", alias="range"),
    _: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[DailyBarSeriesDTO]:
    """Read-only cached OHLCV endpoint; never calls a provider or LLM."""

    try:
        return ApiEnvelope[DailyBarSeriesDTO](data=daily_bar_series(repository, _canonical_ts_code(ts_code), range_name))
    except KeyError as exc:
        raise HTTPException(status_code=404) from exc


@router.get("/{ts_code}/intraday-bars", response_model=ApiEnvelope[IntradayBarSeriesDTO])
def get_intraday_bars(
    ts_code: str,
    period: Literal["1", "5", "15", "30", "60"] = Query(default="5"),
    session_date: date | None = Query(default=None),
    _: CurrentUser = Depends(get_current_user),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[IntradayBarSeriesDTO]:
    """Read only the previously cached intraday bars; never contacts AKShare."""

    code = _canonical_ts_code(ts_code)
    try:
        target_day = session_date or repository.get_latest_intraday_session_date(code, period=period) or date.today()
        bars = repository.get_intraday_bars(code, period=period, session_date=target_day)
    except KeyError as exc:
        raise HTTPException(status_code=404) from exc
    status = repository.get_intraday_cache_status(code, period=period, session_date=target_day)
    labels = {"available": "可用", "unavailable": "来源不可用", "data_missing": "数据缺失"}
    return ApiEnvelope[IntradayBarSeriesDTO](data={
        "ts_code": code, "period": period, "session_date": target_day.isoformat(), "state": labels[status.state],
        "checked_at": status.checked_at, "as_of": status.as_of, "error_code": status.error_code,
        "bars": [{"traded_at": item.traded_at, "open": item.open, "high": item.high, "low": item.low,
                  "close": item.close, "volume": item.volume, "source_id": item.source_id} for item in bars],
    })
