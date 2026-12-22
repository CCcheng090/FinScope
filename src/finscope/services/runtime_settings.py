"""Runtime LLM & data-provider settings helpers, secret masking, and explicit probes.

Secrets stored in ``runtime_settings`` live strictly inside the local SQLite database
under ``data/`` (gitignored) and are never returned in plaintext by any API route.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
import time
from typing import Any

from finscope.config import Settings
from finscope.storage.crypto import decrypt_secret, encrypt_secret, is_encrypted_secret


DEFAULT_LOCAL_USER_ID = "local-owner"
GLOBAL_ONLY_SETTINGS_KEYS = frozenset({"tushare_token"})
USER_SCOPED_SETTINGS_KEYS = frozenset(
    {
        "llm_enabled",
        "llm_base_url",
        "llm_model",
        "llm_api_key",
        "llm_timeout_seconds",
        "llm_max_tokens",
        "llm_thinking_mode",
        "llm_debate_rounds",
        "agent_strategy_pack_id",
        "agent_role_overrides_json",
        "agent_custom_strategy_packs_json",
        "scoring_strategy_id",
    }
)


LLM_PROVIDER_PRESETS: tuple[dict[str, object], ...] = (
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "default_model": "deepseek-flash",
        "models": ["deepseek-flash", "deepseek-v4-pro"],
        "reasoning_models": ["deepseek-v4-pro", "deepseek-reasoner"],
    },
    {
        "id": "dashscope",
        "label": "通义千问 (DashScope)",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-plus",
        "models": ["qwen-plus", "qwen-max", "qwen-turbo", "qwen3-max"],
        "reasoning_models": ["qwen3-max", "qwq-plus"],
    },
    {
        "id": "zhipu",
        "label": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "default_model": "glm-4-plus",
        "models": ["glm-4-plus", "glm-4-air", "glm-4-flash"],
        "reasoning_models": ["glm-z1-plus"],
    },
    {
        "id": "moonshot",
        "label": "Kimi (Moonshot)",
        "base_url": "https://api.moonshot.cn/v1",
        "default_model": "moonshot-v1-32k",
        "models": ["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"],
        "reasoning_models": ["kimi-thinking-preview"],
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"],
        "reasoning_models": ["o3", "o4-mini", "o1"],
    },
    {
        "id": "custom",
        "label": "自定义 OpenAI 兼容",
        "base_url": "",
        "default_model": "",
        "models": [],
        "reasoning_models": [],
    },
)


_REASONING_MODEL_MARKERS = (
    "reasoner",
    "v4-pro",
    "r1",
    "qwq",
    "thinking",
    "o1",
    "o3",
    "o4",
    "qwen3-max",
    "glm-z1",
)
_FAST_MODEL_MARKERS = ("flash", "turbo", "mini", "air", "lite")


def is_reasoning_model(model: str) -> bool:
    """Heuristically detect whether a model supports or defaults to reasoning/thinking."""

    normalized = (model or "").strip().lower()
    if not normalized:
        return False
    if any(marker in normalized for marker in _REASONING_MODEL_MARKERS):
        return True
    if any(marker in normalized for marker in _FAST_MODEL_MARKERS):
        return False
    return False


def is_thinking_active(*, model: str, thinking_mode: str = "auto") -> bool:
    """Return whether hidden reasoning/thinking tokens will consume completion budget."""

    mode = (thinking_mode or "auto").strip().lower()
    if mode == "enabled":
        return True
    if mode == "disabled":
        return False
    return is_reasoning_model(model)


def recommended_max_tokens(
    *,
    model: str,
    thinking_mode: str = "auto",
    debate_rounds: int = 2,
) -> int:
    """Automatically match completion token ceiling to model, thinking mode, and debate rounds."""

    rounds = min(3, max(1, int(debate_rounds)))
    if is_thinking_active(model=model, thinking_mode=thinking_mode):
        return {1: 12288, 2: 16384, 3: 24576}[rounds]
    return {1: 6144, 2: 8192, 3: 10240}[rounds]


def recommended_timeout_seconds(
    *,
    model: str,
    thinking_mode: str = "auto",
    debate_rounds: int = 2,
) -> float:
    """Minimum safe per-call HTTP timeout floor for thinking mode and debate depth."""

    rounds = min(3, max(1, int(debate_rounds)))
    if is_thinking_active(model=model, thinking_mode=thinking_mode):
        return {1: 150.0, 2: 180.0, 3: 240.0}[rounds]
    return {1: 90.0, 2: 120.0, 3: 150.0}[rounds]


def mask_secret(value: str | None) -> str | None:
    """Return a non-reversible display mask for an API key or token."""

    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if len(stripped) <= 8:
        return "****"
    return f"{stripped[:4]}****{stripped[-4:]}"


def _parse_bool(raw: str, fallback: bool) -> bool:
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    return fallback


def merge_settings_with_overrides(base: Settings, overrides: dict[str, str]) -> Settings:
    """Apply persisted SQLite overrides onto environment-backed base settings."""

    if not overrides:
        auto_tokens = recommended_max_tokens(
            model=base.llm_model,
            thinking_mode=base.llm_thinking_mode,
            debate_rounds=base.llm_debate_rounds,
        )
        return replace(base, llm_max_tokens=auto_tokens) if base.llm_max_tokens != auto_tokens else base

    llm_enabled = base.llm_enabled
    if "llm_enabled" in overrides:
        llm_enabled = _parse_bool(overrides["llm_enabled"], base.llm_enabled)

    llm_base_url = base.llm_base_url
    if "llm_base_url" in overrides and overrides["llm_base_url"].strip():
        llm_base_url = overrides["llm_base_url"].strip()

    llm_model = base.llm_model
    if "llm_model" in overrides and overrides["llm_model"].strip():
        llm_model = overrides["llm_model"].strip()

    llm_api_key = base.llm_api_key
    if "llm_api_key" in overrides:
        raw_key = overrides["llm_api_key"].strip()
        llm_api_key = raw_key if raw_key else None

    tushare_token = base.tushare_token
    if "tushare_token" in overrides:
        raw_token = overrides["tushare_token"].strip()
        tushare_token = raw_token if raw_token else None

    llm_timeout_seconds = base.llm_timeout_seconds
    if "llm_timeout_seconds" in overrides:
        try:
            parsed = float(overrides["llm_timeout_seconds"])
            if 5.0 <= parsed <= 600.0:
                llm_timeout_seconds = parsed
        except ValueError:
            pass

    llm_thinking_mode = base.llm_thinking_mode
    if "llm_thinking_mode" in overrides:
        candidate_thinking = overrides["llm_thinking_mode"].strip().lower()
        if candidate_thinking in {"auto", "enabled", "disabled"}:
            llm_thinking_mode = candidate_thinking

    llm_debate_rounds = base.llm_debate_rounds
    if "llm_debate_rounds" in overrides:
        try:
            parsed_rounds = int(overrides["llm_debate_rounds"])
            if 1 <= parsed_rounds <= 3:
                llm_debate_rounds = parsed_rounds
        except ValueError:
            pass

    # Always match token budget automatically to (model, thinking_mode, debate_rounds)
    # so stale saved token caps (e.g. legacy 4096) never truncate multi-round reasoning.
    llm_max_tokens = recommended_max_tokens(
        model=llm_model,
        thinking_mode=llm_thinking_mode,
        debate_rounds=llm_debate_rounds,
    )

    agent_strategy_pack_id = base.agent_strategy_pack_id
    if "agent_strategy_pack_id" in overrides and overrides["agent_strategy_pack_id"].strip():
        agent_strategy_pack_id = overrides["agent_strategy_pack_id"].strip()

    scoring_strategy_id = base.scoring_strategy_id
    if "scoring_strategy_id" in overrides and overrides["scoring_strategy_id"].strip():
        scoring_strategy_id = overrides["scoring_strategy_id"].strip()

    return replace(
        base,
        llm_enabled=llm_enabled,
        llm_base_url=llm_base_url,
        llm_model=llm_model,
        llm_api_key=llm_api_key,
        llm_timeout_seconds=llm_timeout_seconds,
        llm_max_tokens=llm_max_tokens,
        llm_thinking_mode=llm_thinking_mode,
        llm_debate_rounds=llm_debate_rounds,
        agent_strategy_pack_id=agent_strategy_pack_id,
        scoring_strategy_id=scoring_strategy_id,
        tushare_token=tushare_token,
    )


def encrypt_user_api_key(
    raw_key: str,
    *,
    settings: Settings,
    user_id: str = DEFAULT_LOCAL_USER_ID,
) -> str:
    """Encrypt a user's BYOK API key with AES-256-GCM when a master key is configured."""

    cleaned = raw_key.strip()
    if not cleaned:
        return ""
    if settings.master_encryption_key:
        return encrypt_secret(
            cleaned,
            master_key=settings.master_encryption_key,
            aad=f"{user_id}:llm_api_key",
        )
    if settings.auth_required:
        raise ValueError("FINSCOPE_MASTER_ENCRYPTION_KEY is required when auth is enabled")
    return cleaned


def decrypt_user_api_key(
    stored_value: str | None,
    *,
    settings: Settings,
    user_id: str = DEFAULT_LOCAL_USER_ID,
) -> str | None:
    """Decrypt an AES-256-GCM BYOK secret or return legacy local plaintext."""

    if stored_value is None:
        return None
    cleaned = stored_value.strip()
    if not cleaned:
        return None
    if is_encrypted_secret(cleaned):
        if not settings.master_encryption_key:
            return None
        try:
            return decrypt_secret(
                cleaned,
                master_key=settings.master_encryption_key,
                aad=f"{user_id}:llm_api_key",
            )
        except ValueError:
            return None
    return cleaned


def encrypt_platform_secret(raw_value: str, *, settings: Settings, key_name: str) -> str:
    value = raw_value.strip()
    if value and settings.master_encryption_key:
        return encrypt_secret(value, master_key=settings.master_encryption_key, aad=f"platform:{key_name}")
    if value and settings.auth_required:
        raise ValueError("Missing platform encryption key")
    return value


def decrypt_platform_secret(stored_value: str | None, *, settings: Settings, key_name: str) -> str | None:
    value = (stored_value or "").strip()
    if not is_encrypted_secret(value):
        return value or None
    if not settings.master_encryption_key:
        return None
    try:
        return decrypt_secret(value, master_key=settings.master_encryption_key, aad=f"platform:{key_name}")
    except ValueError:
        return None


def resolve_effective_settings(
    base: Settings,
    repository: Any | None,
    *,
    user_id: str = DEFAULT_LOCAL_USER_ID,
    user_role: str | None = None,
) -> tuple[Settings, dict[str, str], datetime | None]:
    """Resolve platform credentials separately from tenant preferences."""

    global_overrides: dict[str, str] = {}
    global_updated_at: datetime | None = None
    global_getter = getattr(repository, "get_runtime_settings", None)
    if callable(global_getter):
        try:
            global_overrides, global_updated_at = global_getter()
        except Exception:
            global_overrides, global_updated_at = {}, None

    user_overrides: dict[str, str] = {}
    user_updated_at: datetime | None = None
    user_getter = getattr(repository, "get_user_settings", None)
    if callable(user_getter):
        try:
            user_overrides, user_updated_at = user_getter(user_id)
        except Exception:
            user_overrides, user_updated_at = {}, None

    cloud_user = base.auth_required and user_id != DEFAULT_LOCAL_USER_ID
    if cloud_user:
        if user_role is None:
            lookup = getattr(repository, "get_user_by_id", None)
            user_role = getattr(lookup(user_id), "role", "user") if lookup else "user"
        merged_overrides = {
            key: value for key, value in global_overrides.items()
            if key in GLOBAL_ONLY_SETTINGS_KEYS or key.startswith("llm_")
        }
        for key in ("agent_strategy_pack_id", "scoring_strategy_id"):
            if key in user_overrides:
                merged_overrides[key] = user_overrides[key]
        if user_role != "admin":
            from finscope.services.agent_strategies import load_builtin_agent_strategy_packs
            from finscope.services.strategy_shadow_diff import load_builtin_scoring_strategies

            platform = merge_settings_with_overrides(base, merged_overrides)
            try:
                rounds = int(user_overrides.get("llm_debate_rounds", ""))
            except ValueError:
                rounds = platform.llm_debate_rounds
            merged_overrides["llm_debate_rounds"] = str(min(2, max(1, rounds)))
            if platform.agent_strategy_pack_id not in load_builtin_agent_strategy_packs():
                merged_overrides["agent_strategy_pack_id"] = "institutional_balanced"
            if platform.scoring_strategy_id not in load_builtin_scoring_strategies():
                merged_overrides["scoring_strategy_id"] = "attention_v4_a_share_balanced"
    else:
        merged_overrides = {**global_overrides, **user_overrides}

    for key in ("llm_api_key", "tushare_token"):
        if key not in merged_overrides:
            continue
        value = merged_overrides[key]
        if base.auth_required and (cloud_user or key not in user_overrides):
            # Background warmups also use the platform token without a tenant.
            value = decrypt_platform_secret(value, settings=base, key_name=key)
        elif key == "llm_api_key":
            value = decrypt_user_api_key(value, settings=base, user_id=user_id)
        elif is_encrypted_secret(value):
            value = decrypt_platform_secret(value, settings=base, key_name=key)
        merged_overrides[key] = value or ""

    updated_candidates = [dt for dt in (global_updated_at, user_updated_at) if dt is not None]
    updated_at = max(updated_candidates) if updated_candidates else None
    return (
        merge_settings_with_overrides(base, merged_overrides),
        merged_overrides,
        updated_at,
    )


def _credential_source(
    *,
    key: str,
    overrides: dict[str, str],
    env_value: str | None,
    effective_value: str | None,
) -> str:
    if not effective_value:
        return "unset"
    if key in overrides and overrides[key].strip():
        return "saved"
    if env_value and env_value.strip():
        return "env"
    return "unset"


def build_runtime_config_projection(
    *,
    base: Settings,
    effective: Settings,
    overrides: dict[str, str],
    updated_at: datetime | None,
    include_tushare: bool = True,
    user_is_multi_tenant: bool = False,
) -> dict[str, Any]:
    """Build a strictly masked DTO payload safe for GET/POST API responses."""

    managed = base.auth_required and not include_tushare
    return {
        "deployment_mode": "cloud" if base.auth_required else "local",
        "llm_managed_by_platform": managed,
        "max_debate_rounds": 2 if managed else 3,
        "can_manage_credentials": not managed,
        "can_customize_strategies": not managed,
        "llm_enabled": effective.can_use_llm if managed else effective.llm_enabled,
        "llm_base_url": "" if managed else effective.llm_base_url,
        "llm_model": "云端托管模型" if managed else effective.llm_model,
        "has_llm_api_key": effective.has_llm_api_key,
        "llm_api_key_masked": None if managed else mask_secret(effective.llm_api_key),
        "llm_api_key_source": ("platform" if effective.has_llm_api_key else "unset") if managed else _credential_source(
            key="llm_api_key",
            overrides=overrides,
            env_value=None if user_is_multi_tenant else base.llm_api_key,
            effective_value=effective.llm_api_key,
        ),
        "llm_timeout_seconds": effective.llm_timeout_seconds,
        "llm_max_tokens": effective.llm_max_tokens,
        "llm_thinking_mode": effective.llm_thinking_mode,
        "llm_debate_rounds": effective.llm_debate_rounds,
        "agent_strategy_pack_id": effective.agent_strategy_pack_id,
        "scoring_strategy_id": effective.scoring_strategy_id,
        "has_tushare_token": effective.has_tushare_token if include_tushare else False,
        "tushare_token_masked": mask_secret(effective.tushare_token) if include_tushare else None,
        "tushare_token_source": (
            _credential_source(
                key="tushare_token",
                overrides=overrides,
                env_value=base.tushare_token,
                effective_value=effective.tushare_token,
            )
            if include_tushare
            else "unset"
        ),
        "updated_at": updated_at.isoformat() if updated_at is not None else None,
        "presets": [] if managed else list(LLM_PROVIDER_PRESETS),
    }


def classify_llm_error(exc: Exception) -> tuple[str, str]:
    """Classify an upstream LLM exception into a safe error code and Chinese detail."""

    status_code = getattr(exc, "status_code", None)
    try:
        numeric_status = int(status_code) if status_code is not None else None
    except (TypeError, ValueError):
        numeric_status = None
    name = type(exc).__name__.lower()
    raw = str(exc).lower()
    if (
        numeric_status == 402
        or "insufficient_balance" in raw
        or "insufficient balance" in raw
        or "balance" in raw
    ):
        return (
            "insufficient_balance",
            "账号余额不足：请前往模型服务商充值或在系统设置中更换 API Key。",
        )
    if (
        numeric_status in {401, 403}
        or "authentication" in name
        or "permission" in name
        or "invalid_api_key" in raw
        or "api key" in raw
        or "unauthorized" in raw
    ):
        return "auth_failed", "认证失败：API Key 无效、已过期或无对应权限。"
    if (
        numeric_status == 404
        or "notfound" in name
        or ("model" in raw and ("not found" in raw or "does not exist" in raw or "not exist" in raw))
    ):
        return "model_not_found", "模型不可用：请检查模型名称与 Base URL 是否匹配。"
    if (
        numeric_status == 429
        or "ratelimit" in name
        or "rate_limit" in raw
        or "rate limit" in raw
        or "quota" in raw
    ):
        return "rate_limited", "请求受限：触发接口频率限制或配额上限，请稍后再试。"
    if "timeout" in name or "timed out" in raw or "timeout" in raw:
        return "timeout", "连接超时：模型响应过慢或网络不可达，请稍后重试。"
    if "connection" in name or "connect" in raw or "ssl" in raw or "dns" in raw:
        return "connection_failed", "网络连接失败：请检查 Base URL 地址与网络连通性。"
    if numeric_status == 400 or "badrequest" in name or "invalid_request" in raw:
        return "bad_request", "请求参数不兼容：请检查模型名称与思考模式设置。"
    if (
        (numeric_status is not None and 500 <= numeric_status < 600)
        or "internalserver" in name
        or "serviceunavailable" in name
        or "overloaded" in raw
    ):
        return "provider_unavailable", "模型服务商暂时不可用（5xx），请稍后重试。"
    return "probe_failed", "模型连接探测失败：请核对 Base URL、模型名称与 API Key。"


_PROBE_TO_WORKFLOW_ERROR_CODE: dict[str, str] = {
    "insufficient_balance": "llm_insufficient_balance",
    "auth_failed": "llm_auth_failed",
    "model_not_found": "llm_model_not_found",
    "rate_limited": "llm_rate_limited",
    "timeout": "llm_timeout",
    "connection_failed": "llm_connection_failed",
    "bad_request": "llm_bad_request",
    "provider_unavailable": "llm_provider_unavailable",
}


def classify_llm_workflow_error_code(exc: Exception) -> str:
    """Map an upstream LLM client exception to a stable, credential-safe workflow error code."""

    probe_code, _ = classify_llm_error(exc)
    return _PROBE_TO_WORKFLOW_ERROR_CODE.get(probe_code, "llm_request_failed")


_RESEARCH_ERROR_DETAILS: dict[str, tuple[str, str]] = {
    "trial_quota_exhausted": ("免费试用次数已用完", "请联系管理员获取更多额度，或使用本地部署工作台配合自有 API Key 无限生成。"),
    "llm_insufficient_balance": (
        "模型账号余额不足",
        "当前 API Key 余额不足（HTTP 402），请前往模型服务商充值或在系统设置中更换 API Key。",
    ),
    "llm_auth_failed": (
        "API Key 认证失败",
        "当前 API Key 无效、已过期或无调用权限（HTTP 401/403），请在系统设置中核对并测试连接。",
    ),
    "llm_model_not_found": (
        "所选模型不可用",
        "模型名称与 Base URL 不匹配或模型已下线（HTTP 404），请在系统设置中重新选择模型。",
    ),
    "llm_rate_limited": (
        "触发接口频率限制",
        "模型服务商返回限流或配额上限（HTTP 429），请稍后重试。",
    ),
    "llm_timeout": (
        "模型响应超时",
        "本次多智能体推理耗时超出上限，请稍后重试，或适当降低辩论轮次 / 将思考模式设为自动。",
    ),
    "llm_connection_failed": (
        "无法连接模型服务",
        "网络或代理连接失败，请检查网络连通性与系统设置中的 Base URL。",
    ),
    "llm_bad_request": (
        "模型请求参数不兼容",
        "模型接口拒绝了当前请求参数（HTTP 400），请检查模型名称与思考模式配置。",
    ),
    "llm_provider_unavailable": (
        "模型服务商暂时不可用",
        "上游模型服务出现临时故障（5xx），请稍后重试。",
    ),
    "llm_not_configured": (
        "未启用大模型服务",
        "请先在系统设置中启用大模型并填写有效的 API Key。",
    ),
    "llm_unavailable": (
        "大模型运行环境不可用",
        "请先检查系统设置中的大模型开关与 API Key 配置。",
    ),
    "llm_output_invalid": (
        "模型输出未通过结构校验",
        "模型未能返回符合证据契约的结构化结论，请重试或切换更稳定的模型。",
    ),
    "research_context_invalid": (
        "单股研究上下文不足",
        "当前标的缺少生成简报所需的基础评分卡数据，请先刷新单股缓存后重试。",
    ),
}


def describe_research_error(error_code: str | None) -> tuple[str, str]:
    """Return a concise Chinese (title, detail) pair for a research failure code."""

    if error_code and error_code in _RESEARCH_ERROR_DETAILS:
        return _RESEARCH_ERROR_DETAILS[error_code]
    return (
        "深度研究简报未完成",
        "模型接口请求失败，请在系统设置中点击「测试连接」排查 API Key、余额与网络状态。",
    )


def _classify_llm_error(exc: Exception) -> tuple[str, str]:
    return classify_llm_error(exc)


def test_llm_connection(
    *,
    api_key: str,
    base_url: str,
    model: str,
    timeout_seconds: float = 20.0,
) -> dict[str, Any]:
    """Run one minimal OpenAI-compatible chat probe without exposing any secret."""

    t0 = time.perf_counter()
    if not api_key.strip():
        return {
            "ok": False,
            "target": "llm",
            "provider_url": base_url,
            "model": model,
            "latency_ms": 0,
            "message": "未配置 API Key，请先填写后再测试连接。",
            "error_code": "api_key_missing",
        }
    try:
        from openai import OpenAI

        probe_timeout = min(max(float(timeout_seconds), 5.0), 25.0)
        client = OpenAI(
            api_key=api_key.strip(),
            base_url=base_url.strip(),
            timeout=probe_timeout,
            max_retries=0,
        )
        kwargs: dict[str, Any] = {
            "model": model.strip(),
            "messages": [{"role": "user", "content": "请回复OK"}],
            "max_tokens": 32,
            "temperature": 0,
        }
        if "deepseek" in base_url.lower() and not is_reasoning_model(model):
            kwargs["extra_body"] = {"thinking": {"type": "disabled"}}
        response = client.chat.completions.create(**kwargs)
        latency_ms = int(round((time.perf_counter() - t0) * 1000))
        resolved_model = str(getattr(response, "model", None) or model.strip())
        return {
            "ok": True,
            "target": "llm",
            "provider_url": base_url.strip(),
            "model": resolved_model,
            "latency_ms": latency_ms,
            "message": f"连接成功，模型 {resolved_model} 正常响应（{latency_ms} ms）。",
            "error_code": None,
        }
    except Exception as exc:
        latency_ms = int(round((time.perf_counter() - t0) * 1000))
        error_code, message = _classify_llm_error(exc)
        return {
            "ok": False,
            "target": "llm",
            "provider_url": base_url.strip(),
            "model": model.strip(),
            "latency_ms": latency_ms,
            "message": message,
            "error_code": error_code,
        }


def test_tushare_connection(*, token: str) -> dict[str, Any]:
    """Run one lightweight Tushare query to verify token validity safely."""

    t0 = time.perf_counter()
    cleaned = token.strip()
    if not cleaned:
        return {
            "ok": False,
            "target": "tushare",
            "provider_url": "https://api.tushare.pro",
            "model": None,
            "latency_ms": 0,
            "message": "未配置 Tushare Token（当前可正常使用 AKShare/Baostock/新浪免费数据源组合）。",
            "error_code": "token_missing",
        }
    try:
        import tushare as ts

        pro = ts.pro_api(cleaned)
        # Try lightweight daily bar first (available even on entry-level tokens),
        # then fall back to stock_basic.
        frame = None
        last_exc: Exception | None = None
        for probe in (
            lambda: pro.daily(ts_code="000001.SZ", limit=1),
            lambda: pro.stock_basic(exchange="", list_status="L", fields="ts_code,name", limit=1),
        ):
            try:
                frame = probe()
                if frame is not None:
                    break
            except Exception as exc:
                last_exc = exc
        latency_ms = int(round((time.perf_counter() - t0) * 1000))
        if frame is None:
            raise last_exc or RuntimeError("empty response")
        row_count = len(frame)
        return {
            "ok": True,
            "target": "tushare",
            "provider_url": "https://api.tushare.pro",
            "model": None,
            "latency_ms": latency_ms,
            "message": f"Tushare Token 验证成功，基础行情接口已连通（返回 {row_count} 条，{latency_ms} ms）。",
            "error_code": None,
        }
    except Exception as exc:
        latency_ms = int(round((time.perf_counter() - t0) * 1000))
        raw = str(exc)
        if "token" in raw.lower() or "不对" in raw or "无效" in raw:
            error_code = "invalid_token"
            message = "Tushare Token 无效，请核对后重试。"
        elif "权限" in raw or "积分" in raw:
            error_code = "permission_limited"
            message = "Tushare Token 有效但基础接口权限受限，系统仍会自动回退免费数据源。"
        elif "频率" in raw or "超限" in raw:
            error_code = "rate_limited"
            message = "Tushare 接口触发频率限制，请稍后再试。"
        else:
            error_code = "connection_failed"
            message = "Tushare 连接探测失败，请检查网络或 Token 配置。"
        return {
            "ok": False,
            "target": "tushare",
            "provider_url": "https://api.tushare.pro",
            "model": None,
            "latency_ms": latency_ms,
            "message": message,
            "error_code": error_code,
        }
