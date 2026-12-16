"""Read-only operational status endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from finscope.api.deps import get_repository, get_settings
from finscope.api.schemas.common import ApiEnvelope
from finscope.api.schemas.operations import (
    AgentStrategiesDTO,
    AgentStrategyActivateRequest,
    AgentStrategyImportRequest,
    ConnectionTestResultDTO,
    HealthDTO,
    LLMConnectionTestRequest,
    LatestCsi300RefreshDTO,
    LatestScanDTO,
    RuntimeConfigDTO,
    RuntimeConfigUpdateRequest,
    ScoringShadowDiffRequest,
    ScoringStrategiesDTO,
    ScoringStrategyActivateRequest,
    ScoringStrategyImportRequest,
    ShadowDiffResultDTO,
    TushareConnectionTestRequest,
    WarmupStatusDTO,
)
from finscope.services.agent_strategies import AgentStrategyService
from finscope.services.strategy_shadow_diff import ScoringStrategyService
from finscope.services.read_models import latest_scan
from finscope.services.runtime_settings import (
    build_runtime_config_projection,
    merge_settings_with_overrides,
    resolve_effective_settings,
    test_llm_connection,
    test_tushare_connection,
)
from finscope.config import Settings
from finscope.storage import SQLiteRepository


router = APIRouter(prefix="/operations", tags=["operations"])


def _latest_scan_summary(repository: SQLiteRepository) -> dict[str, str | None] | None:
    latest = repository.latest_scheduled_scan_run()
    if latest is None:
        return None
    return {
        "status": latest.status,
        "scope": latest.scope,
        "trading_date": latest.trading_date,
        "error_code": latest.error_code,
    }


def _health_state(*, daily_bar_count: int, latest_scan: dict[str, str | None] | None) -> str:
    if latest_scan is not None and latest_scan["status"] == "failed":
        return "scheduled_failed"
    if latest_scan is not None and latest_scan["status"] == "running":
        return "scheduled_running"
    return "cache_ready" if daily_bar_count else "no_cache"


@router.get("/health", response_model=ApiEnvelope[HealthDTO])
def get_health(
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[HealthDTO]:
    """Report local cache status without contacting any provider or LLM."""

    daily_bar_count = repository.count_daily_bars()
    latest_cache_at = repository.latest_data_time()
    latest_scan = _latest_scan_summary(repository)
    return ApiEnvelope[HealthDTO](
        data={
            "schema_ready": True,
            "daily_bar_count": daily_bar_count,
            "latest_cache_at": latest_cache_at.isoformat() if latest_cache_at else None,
            "latest_scheduled_scan": latest_scan,
            "state": _health_state(
                daily_bar_count=daily_bar_count,
                latest_scan=latest_scan,
            ),
            "app_version": settings.app_version,
        }
    )


@router.get("/scans/latest", response_model=ApiEnvelope[LatestScanDTO])
def get_latest_scan(repository: SQLiteRepository = Depends(get_repository)) -> ApiEnvelope[LatestScanDTO]:
    """Return the persisted ledger row only; this endpoint never runs a scan."""

    return ApiEnvelope[LatestScanDTO](data={"latest_scheduled_scan": latest_scan(repository)})


@router.get("/csi300-refresh/latest", response_model=ApiEnvelope[LatestCsi300RefreshDTO])
def get_latest_csi300_refresh(
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[LatestCsi300RefreshDTO]:
    """Return only the retained CSI 300 refresh ledger; no action/provider/LLM."""

    latest = repository.get_latest_csi300_cache_refresh_run()
    if latest is None:
        payload = None
    else:
        payload = {
            "run_id": latest.run_id,
            "status": latest.status,
            "total_count": latest.total_count,
            "succeeded_count": latest.succeeded_count,
            "partial_count": latest.partial_count,
            "failed_count": latest.failed_count,
            "skipped_count": latest.skipped_count,
            "created_at": latest.created_at,
            "started_at": latest.started_at,
            "completed_at": latest.completed_at,
            "updated_at": latest.updated_at,
            "error_code": latest.error_code,
        }
    return ApiEnvelope[LatestCsi300RefreshDTO](data={"latest_csi300_refresh": payload})


@router.get("/warmup-status", response_model=ApiEnvelope[WarmupStatusDTO])
def get_warmup_status(
    request: Request,
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[WarmupStatusDTO]:
    """Read-only status of startup/background full-market warmup; never triggers work."""

    coordinator = getattr(request.app.state, "warmup_coordinator", None)
    if coordinator is not None:
        return ApiEnvelope[WarmupStatusDTO](data=coordinator.status().as_dict())

    page = repository.query_screener(scope="all", page=1, page_size=1)
    total = int(page.summary.get("total_count") or 0)
    scored = int(page.summary.get("scored_count") or 0)
    latest_as_of = page.summary.get("latest_as_of")
    data_as_of = str(latest_as_of)[:10] if latest_as_of else None
    if total > 0:
        return ApiEnvelope[WarmupStatusDTO](
            data={
                "state": "ready",
                "stage": "ready",
                "stage_label": "本地缓存已就绪",
                "progress_percent": 100,
                "data_as_of": data_as_of,
                "covered_count": total,
                "total_count": total,
                "scored_count": scored,
            }
        )
    return ApiEnvelope[WarmupStatusDTO](
        data={
            "state": "idle",
            "stage": "idle",
            "stage_label": "尚未执行全市场预热",
            "progress_percent": 0,
            "data_as_of": None,
            "covered_count": 0,
            "total_count": 0,
            "scored_count": 0,
        }
    )


@router.get("/runtime-config", response_model=ApiEnvelope[RuntimeConfigDTO])
def get_runtime_config(
    request: Request,
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[RuntimeConfigDTO]:
    """Return masked LLM & Tushare settings; strictly read-only, never leaks secrets."""

    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective, overrides, updated_at = resolve_effective_settings(base_settings, repository)
    return ApiEnvelope[RuntimeConfigDTO](
        data=build_runtime_config_projection(
            base=base_settings,
            effective=effective,
            overrides=overrides,
            updated_at=updated_at,
        )
    )


@router.post("/runtime-config", response_model=ApiEnvelope[RuntimeConfigDTO])
def update_runtime_config(
    payload: RuntimeConfigUpdateRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[RuntimeConfigDTO]:
    """Persist LLM & Tushare overrides to local SQLite and hot-reload app settings."""

    updates: dict[str, str | None] = {}
    if payload.llm_enabled is not None:
        updates["llm_enabled"] = "true" if payload.llm_enabled else "false"
    if payload.llm_base_url is not None:
        updates["llm_base_url"] = payload.llm_base_url
    if payload.llm_model is not None:
        updates["llm_model"] = payload.llm_model
    if payload.llm_timeout_seconds is not None:
        updates["llm_timeout_seconds"] = str(payload.llm_timeout_seconds)
    # Token limits are auto-matched to (model, thinking_mode, debate_rounds); clear any legacy cap.
    updates["llm_max_tokens"] = None
    if payload.llm_thinking_mode is not None:
        updates["llm_thinking_mode"] = payload.llm_thinking_mode
    if payload.llm_debate_rounds is not None:
        updates["llm_debate_rounds"] = str(payload.llm_debate_rounds)

    if payload.clear_llm_api_key:
        updates["llm_api_key"] = ""
    elif payload.llm_api_key is not None and payload.llm_api_key.strip():
        updates["llm_api_key"] = payload.llm_api_key.strip()

    if payload.clear_tushare_token:
        updates["tushare_token"] = ""
    elif payload.tushare_token is not None and payload.tushare_token.strip():
        updates["tushare_token"] = payload.tushare_token.strip()

    if updates:
        overrides, updated_at = repository.set_runtime_settings(updates)
    else:
        overrides, updated_at = repository.get_runtime_settings()

    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective = merge_settings_with_overrides(base_settings, overrides)
    request.app.state.settings = effective
    coordinator = getattr(request.app.state, "warmup_coordinator", None)
    if coordinator is not None and hasattr(coordinator, "_settings"):
        coordinator._settings = effective

    return ApiEnvelope[RuntimeConfigDTO](
        data=build_runtime_config_projection(
            base=base_settings,
            effective=effective,
            overrides=overrides,
            updated_at=updated_at,
        )
    )


@router.post("/runtime-config/test-llm", response_model=ApiEnvelope[ConnectionTestResultDTO])
def probe_llm_connection(
    request: Request,
    payload: LLMConnectionTestRequest | None = None,
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ConnectionTestResultDTO]:
    """Explicit user-triggered LLM connectivity probe; supports draft values before saving."""

    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective, _, _ = resolve_effective_settings(base_settings, repository)
    draft = payload or LLMConnectionTestRequest()
    api_key = (
        draft.llm_api_key.strip()
        if draft.llm_api_key is not None and draft.llm_api_key.strip()
        else (effective.llm_api_key or "")
    )
    base_url = draft.llm_base_url or effective.llm_base_url
    model = draft.llm_model or effective.llm_model
    timeout_seconds = draft.llm_timeout_seconds or effective.llm_timeout_seconds

    tester = getattr(request.app.state, "llm_connection_tester", test_llm_connection)
    result = tester(
        api_key=api_key,
        base_url=base_url,
        model=model,
        timeout_seconds=timeout_seconds,
    )
    return ApiEnvelope[ConnectionTestResultDTO](data=result)


@router.post("/runtime-config/test-tushare", response_model=ApiEnvelope[ConnectionTestResultDTO])
def probe_tushare_connection(
    request: Request,
    payload: TushareConnectionTestRequest | None = None,
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ConnectionTestResultDTO]:
    """Explicit user-triggered Tushare token probe; supports draft token before saving."""

    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective, _, _ = resolve_effective_settings(base_settings, repository)
    draft = payload or TushareConnectionTestRequest()
    token = (
        draft.tushare_token.strip()
        if draft.tushare_token is not None and draft.tushare_token.strip()
        else (effective.tushare_token or "")
    )

    tester = getattr(request.app.state, "tushare_connection_tester", test_tushare_connection)
    result = tester(token=token)
    return ApiEnvelope[ConnectionTestResultDTO](data=result)


@router.get("/agent-strategies", response_model=ApiEnvelope[AgentStrategiesDTO])
def get_agent_strategies(
    request: Request,
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[AgentStrategiesDTO]:
    """Read-only projection of built-in and local Agent preset strategy packs."""

    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective, _, _ = resolve_effective_settings(base_settings, repository)
    service = AgentStrategyService(repository)
    return ApiEnvelope[AgentStrategiesDTO](
        data=service.build_projection(fallback_pack_id=effective.agent_strategy_pack_id)
    )


@router.post("/agent-strategies/active", response_model=ApiEnvelope[AgentStrategiesDTO])
def activate_agent_strategy(
    payload: AgentStrategyActivateRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[AgentStrategiesDTO]:
    """Switch active Agent strategy pack and/or persist per-role notes and model overrides."""

    service = AgentStrategyService(repository)
    try:
        data = service.save_active_selection(
            pack_id=payload.pack_id,
            role_overrides=(
                {k: v.model_dump() for k, v in payload.role_overrides.items()}
                if payload.role_overrides is not None
                else None
            ),
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective, _, _ = resolve_effective_settings(base_settings, repository)
    request.app.state.settings = effective
    return ApiEnvelope[AgentStrategiesDTO](data=data)


@router.post("/agent-strategies/import", response_model=ApiEnvelope[AgentStrategiesDTO])
def import_agent_strategy(
    payload: AgentStrategyImportRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[AgentStrategiesDTO]:
    """Validate and persist a portable credential-free JSON Agent strategy pack."""

    service = AgentStrategyService(repository)
    try:
        data = service.import_pack(payload.pack, activate=payload.activate)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective, _, _ = resolve_effective_settings(base_settings, repository)
    request.app.state.settings = effective
    return ApiEnvelope[AgentStrategiesDTO](data=data)


@router.post("/agent-strategies/reset", response_model=ApiEnvelope[AgentStrategiesDTO])
def reset_agent_strategy(
    request: Request,
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[AgentStrategiesDTO]:
    """Restore repository default Agent strategy pack and clear local overrides."""

    service = AgentStrategyService(repository)
    data = service.reset_to_default()
    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective, _, _ = resolve_effective_settings(base_settings, repository)
    request.app.state.settings = effective
    return ApiEnvelope[AgentStrategiesDTO](data=data)


@router.get("/scoring-strategies", response_model=ApiEnvelope[ScoringStrategiesDTO])
def get_scoring_strategies(
    request: Request,
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ScoringStrategiesDTO]:
    """Read-only projection of registered deterministic scoring strategies."""

    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective, _, _ = resolve_effective_settings(base_settings, repository)
    service = ScoringStrategyService(repository)
    return ApiEnvelope[ScoringStrategiesDTO](
        data=service.build_projection(fallback_strategy_id=effective.scoring_strategy_id)
    )


@router.post("/scoring-strategies/preview-diff", response_model=ApiEnvelope[ShadowDiffResultDTO])
def preview_scoring_strategy_diff(
    payload: ScoringShadowDiffRequest,
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ShadowDiffResultDTO]:
    """Read-only full-market shadow comparison on local SQLite cache; never mutates scores."""

    service = ScoringStrategyService(repository)
    try:
        result = service.preview_shadow_diff(
            candidate_strategy_id=payload.candidate_strategy_id,
            candidate_spec_payload=payload.candidate_spec,
            baseline_strategy_id=payload.baseline_strategy_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ApiEnvelope[ShadowDiffResultDTO](data=result)


@router.post("/scoring-strategies/activate", response_model=ApiEnvelope[ScoringStrategiesDTO])
def activate_scoring_strategy(
    payload: ScoringStrategyActivateRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ScoringStrategiesDTO]:
    """Activate one scoring strategy and locally recompute cached screener snapshots."""

    service = ScoringStrategyService(repository)
    try:
        data = service.activate_strategy(payload.strategy_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective, _, _ = resolve_effective_settings(base_settings, repository)
    request.app.state.settings = effective
    return ApiEnvelope[ScoringStrategiesDTO](data=data)


@router.post("/scoring-strategies/import", response_model=ApiEnvelope[ScoringStrategiesDTO])
def import_scoring_strategy(
    payload: ScoringStrategyImportRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
    repository: SQLiteRepository = Depends(get_repository),
) -> ApiEnvelope[ScoringStrategiesDTO]:
    """Validate and persist a custom JSON scoring strategy specification."""

    service = ScoringStrategyService(repository)
    try:
        data = service.import_strategy(payload.strategy, activate=payload.activate)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    base_settings = getattr(request.app.state, "base_env_settings", settings)
    effective, _, _ = resolve_effective_settings(base_settings, repository)
    request.app.state.settings = effective
    return ApiEnvelope[ScoringStrategiesDTO](data=data)
