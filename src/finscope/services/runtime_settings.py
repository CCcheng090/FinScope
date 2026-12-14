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


LLM_PROVIDER_PRESETS: tuple[dict[str, object], ...] = (
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com",
        "default_model": "deepseek-flash",
        "models": ["deepseek-flash", "deepseek-v4-pro"],
    },
    {
        "id": "dashscope",
        "label": "通义千问 (DashScope)",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-plus",
        "models": ["qwen-plus", "qwen-max", "qwen-turbo", "qwen3-max"],
    },
    {
        "id": "zhipu",
        "label": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "default_model": "glm-4-plus",
        "models": ["glm-4-plus", "glm-4-air", "glm-4-flash"],
    },
    {
        "id": "moonshot",
        "label": "Kimi (Moonshot)",
        "base_url": "https://api.moonshot.cn/v1",
        "default_model": "moonshot-v1-32k",
        "models": ["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"],
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"],
    },
    {
        "id": "custom",
        "label": "自定义 OpenAI 兼容",
        "base_url": "",
        "default_model": "",
        "models": [],
    },
)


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
        return base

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
            if 5.0 <= parsed <= 300.0:
                llm_timeout_seconds = parsed
        except ValueError:
            pass

    llm_max_tokens = base.llm_max_tokens
    if "llm_max_tokens" in overrides:
        try:
            parsed_int = int(overrides["llm_max_tokens"])
            if 256 <= parsed_int <= 32768:
                llm_max_tokens = parsed_int
        except ValueError:
            pass

    return replace(
        base,
        llm_enabled=llm_enabled,
        llm_base_url=llm_base_url,
        llm_model=llm_model,
        llm_api_key=llm_api_key,
        llm_timeout_seconds=llm_timeout_seconds,
        llm_max_tokens=llm_max_tokens,
        tushare_token=tushare_token,
    )


def resolve_effective_settings(
    base: Settings,
    repository: Any | None,
) -> tuple[Settings, dict[str, str], datetime | None]:
    """Read persisted overrides safely (read-only compatible) and merge over base settings."""

    if repository is None:
        return base, {}, None
    getter = getattr(repository, "get_runtime_settings", None)
    if not callable(getter):
        return base, {}, None
    try:
        overrides, updated_at = getter()
    except Exception:
        return base, {}, None
    return merge_settings_with_overrides(base, overrides), overrides, updated_at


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
) -> dict[str, Any]:
    """Build a strictly masked DTO payload safe for GET/POST API responses."""

    return {
        "llm_enabled": effective.llm_enabled,
        "llm_base_url": effective.llm_base_url,
        "llm_model": effective.llm_model,
        "has_llm_api_key": effective.has_llm_api_key,
        "llm_api_key_masked": mask_secret(effective.llm_api_key),
        "llm_api_key_source": _credential_source(
            key="llm_api_key",
            overrides=overrides,
            env_value=base.llm_api_key,
            effective_value=effective.llm_api_key,
        ),
        "llm_timeout_seconds": effective.llm_timeout_seconds,
        "llm_max_tokens": effective.llm_max_tokens,
        "has_tushare_token": effective.has_tushare_token,
        "tushare_token_masked": mask_secret(effective.tushare_token),
        "tushare_token_source": _credential_source(
            key="tushare_token",
            overrides=overrides,
            env_value=base.tushare_token,
            effective_value=effective.tushare_token,
        ),
        "updated_at": updated_at.isoformat() if updated_at is not None else None,
        "presets": list(LLM_PROVIDER_PRESETS),
    }


def _classify_llm_error(exc: Exception) -> tuple[str, str]:
    status_code = getattr(exc, "status_code", None)
    name = type(exc).__name__.lower()
    raw = str(exc).lower()
    if status_code in {401, 403} or "authentication" in name or "api key" in raw or "unauthorized" in raw:
        return "auth_failed", "认证失败：API Key 无效、已过期或无对应权限。"
    if status_code == 404 or "notfound" in name or "model" in raw and ("not found" in raw or "does not exist" in raw):
        return "model_not_found", "模型不可用：请检查模型名称与 Base URL 是否匹配。"
    if status_code == 429 or "ratelimit" in name or "quota" in raw or "balance" in raw:
        return "rate_limited", "请求受限：账号余额不足或触发接口频率限制。"
    if "timeout" in name or "timed out" in raw:
        return "timeout", "连接超时：请检查网络代理或 Base URL 是否可达。"
    if "connection" in name or "connect" in raw:
        return "connection_failed", "网络连接失败：请检查 Base URL 地址与网络连通性。"
    return "probe_failed", "模型连接探测失败：请核对 Base URL、模型名称与 API Key。"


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
            "max_tokens": 8,
            "temperature": 0,
        }
        if "deepseek" in base_url.lower():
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
