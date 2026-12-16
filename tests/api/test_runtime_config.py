"""TDD tests for runtime LLM & Tushare settings persistence, masking, hot reload, and connection tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from finscope.api.main import create_app
from finscope.config import Settings
from finscope.storage import SQLiteRepository


def _make_app(tmp_path: Path, **setting_overrides):
    db_path = tmp_path / "runtime_cfg.sqlite3"
    repo = SQLiteRepository(db_path)
    base_settings = Settings(
        environment="test",
        database_path=db_path,
        auto_warmup=False,
        tushare_token=setting_overrides.pop("tushare_token", "env_tushare_token_9876543210"),
        llm_api_key=setting_overrides.pop("llm_api_key", "sk-env-secret-key-1234567890"),
        llm_base_url=setting_overrides.pop("llm_base_url", "https://api.deepseek.com"),
        llm_model=setting_overrides.pop("llm_model", "deepseek-flash"),
        llm_enabled=setting_overrides.pop("llm_enabled", False),
        **setting_overrides,
    )
    app = create_app(settings=base_settings, repository=repo)
    return app, repo, db_path


def test_get_runtime_config_masks_secrets_and_returns_presets(tmp_path: Path) -> None:
    app, _repo, _db = _make_app(tmp_path)
    client = TestClient(app)

    res = client.get("/api/v1/operations/runtime-config")
    assert res.status_code == 200
    body_text = res.text
    assert "sk-env-secret-key-1234567890" not in body_text
    assert "env_tushare_token_9876543210" not in body_text

    data = res.json()["data"]
    assert data["llm_enabled"] is False
    assert data["llm_base_url"] == "https://api.deepseek.com"
    assert data["llm_model"] == "deepseek-flash"
    assert data["has_llm_api_key"] is True
    assert data["llm_api_key_masked"] == "sk-e****7890"
    assert data["llm_api_key_source"] == "env"
    assert data["has_tushare_token"] is True
    assert data["tushare_token_masked"] == "env_****3210"
    assert data["tushare_token_source"] == "env"
    assert len(data["presets"]) >= 4
    deepseek_preset = next(item for item in data["presets"] if item["id"] == "deepseek")
    assert deepseek_preset["default_model"] == "deepseek-flash"
    assert deepseek_preset["models"] == ["deepseek-flash", "deepseek-v4-pro"]


def test_post_runtime_config_persists_hot_reloads_preserves_and_clears_secrets(tmp_path: Path) -> None:
    app, _repo, db_path = _make_app(tmp_path)
    client = TestClient(app)

    # 1. Save new LLM + Tushare credentials
    save = client.post(
        "/api/v1/operations/runtime-config",
        json={
            "llm_enabled": True,
            "llm_base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "llm_model": "qwen-plus",
            "llm_api_key": "sk-new-qwen-secret-abcd1234",
            "llm_timeout_seconds": 60,
            "llm_max_tokens": 2048,
            "tushare_token": "ts-new-token-zzzz9999",
        },
    )
    assert save.status_code == 200
    assert "sk-new-qwen-secret-abcd1234" not in save.text
    assert "ts-new-token-zzzz9999" not in save.text

    saved = save.json()["data"]
    assert saved["llm_enabled"] is True
    assert saved["llm_base_url"] == "https://dashscope.aliyuncs.com/compatible-mode/v1"
    assert saved["llm_model"] == "qwen-plus"
    assert saved["llm_api_key_masked"] == "sk-n****1234"
    assert saved["llm_api_key_source"] == "saved"
    assert saved["tushare_token_masked"] == "ts-n****9999"
    assert saved["tushare_token_source"] == "saved"
    assert saved["llm_timeout_seconds"] == 60.0
    assert saved["llm_max_tokens"] == 8192

    # Verify in-memory app.state.settings hot-reloaded immediately
    assert app.state.settings.llm_enabled is True
    assert app.state.settings.llm_model == "qwen-plus"
    assert app.state.settings.llm_api_key == "sk-new-qwen-secret-abcd1234"
    assert app.state.settings.tushare_token == "ts-new-token-zzzz9999"

    # 2. Updating only model without sending keys preserves saved secrets
    update_model = client.post(
        "/api/v1/operations/runtime-config",
        json={"llm_model": "qwen-max"},
    )
    assert update_model.status_code == 200
    d2 = update_model.json()["data"]
    assert d2["llm_model"] == "qwen-max"
    assert d2["llm_api_key_masked"] == "sk-n****1234"
    assert d2["tushare_token_masked"] == "ts-n****9999"

    # 3. Restart simulation: fresh create_app reading same DB retains saved overrides
    fresh_app = create_app(
        settings=Settings(
            environment="test",
            database_path=db_path,
            auto_warmup=False,
            llm_api_key="sk-env-secret-key-1234567890",
            tushare_token="env_tushare_token_9876543210",
        ),
        repository=SQLiteRepository(db_path),
    )
    fresh_client = TestClient(fresh_app)
    res_fresh = fresh_client.get("/api/v1/operations/runtime-config")
    assert res_fresh.status_code == 200
    df = res_fresh.json()["data"]
    assert df["llm_model"] == "qwen-max"
    assert df["llm_api_key_masked"] == "sk-n****1234"
    assert df["tushare_token_masked"] == "ts-n****9999"

    # 4. Explicit clear overrides even env-provided credentials
    cleared = fresh_client.post(
        "/api/v1/operations/runtime-config",
        json={"clear_llm_api_key": True, "clear_tushare_token": True},
    )
    assert cleared.status_code == 200
    dc = cleared.json()["data"]
    assert dc["has_llm_api_key"] is False
    assert dc["llm_api_key_masked"] is None
    assert dc["llm_api_key_source"] == "unset"
    assert dc["has_tushare_token"] is False
    assert dc["tushare_token_masked"] is None
    assert dc["tushare_token_source"] == "unset"
    assert fresh_app.state.settings.llm_api_key is None
    assert fresh_app.state.settings.tushare_token is None


def test_post_runtime_config_rejects_invalid_fields(tmp_path: Path) -> None:
    app, _repo, _db = _make_app(tmp_path)
    client = TestClient(app)

    bad_url = client.post(
        "/api/v1/operations/runtime-config",
        json={"llm_base_url": "ftp://invalid.example.com"},
    )
    assert bad_url.status_code == 422

    bad_model = client.post(
        "/api/v1/operations/runtime-config",
        json={"llm_model": "   "},
    )
    assert bad_model.status_code == 422


def test_connection_test_endpoints_support_draft_and_saved_credentials_without_leaking_secrets(
    tmp_path: Path,
) -> None:
    app, _repo, _db = _make_app(tmp_path)
    seen_llm: list[dict[str, object]] = []
    seen_ts: list[str] = []

    def fake_llm_tester(*, api_key: str, base_url: str, model: str, timeout_seconds: float):
        seen_llm.append({"api_key": api_key, "base_url": base_url, "model": model, "timeout": timeout_seconds})
        if api_key == "sk-bad-secret-value-0000":
            return {
                "ok": False,
                "target": "llm",
                "provider_url": base_url,
                "model": model,
                "latency_ms": 120,
                "message": "认证失败：API Key 无效或已过期",
                "error_code": "auth_failed",
            }
        return {
            "ok": True,
            "target": "llm",
            "provider_url": base_url,
            "model": model,
            "latency_ms": 234,
            "message": f"连接成功，模型 {model} 响应正常（234 ms）",
            "error_code": None,
        }

    def fake_ts_tester(*, token: str):
        seen_ts.append(token)
        return {
            "ok": True,
            "target": "tushare",
            "provider_url": "https://api.tushare.pro",
            "model": None,
            "latency_ms": 180,
            "message": "Tushare Token 验证成功（180 ms）",
            "error_code": None,
        }

    app.state.llm_connection_tester = fake_llm_tester
    app.state.tushare_connection_tester = fake_ts_tester
    client = TestClient(app)

    # Test LLM using saved/env key + draft model override
    r1 = client.post(
        "/api/v1/operations/runtime-config/test-llm",
        json={"llm_model": "deepseek-v4-pro"},
    )
    assert r1.status_code == 200
    assert r1.json()["data"]["ok"] is True
    assert seen_llm[-1]["api_key"] == "sk-env-secret-key-1234567890"
    assert seen_llm[-1]["model"] == "deepseek-v4-pro"
    assert "sk-env-secret-key-1234567890" not in r1.text

    # Test LLM with draft failing key -> safe error without leaking secret
    r2 = client.post(
        "/api/v1/operations/runtime-config/test-llm",
        json={"llm_api_key": "sk-bad-secret-value-0000"},
    )
    assert r2.status_code == 200
    assert r2.json()["data"]["ok"] is False
    assert r2.json()["data"]["error_code"] == "auth_failed"
    assert "sk-bad-secret-value-0000" not in r2.text

    # Test Tushare using draft token
    r3 = client.post(
        "/api/v1/operations/runtime-config/test-tushare",
        json={"tushare_token": "ts-draft-token-55556666"},
    )
    assert r3.status_code == 200
    assert r3.json()["data"]["ok"] is True
    assert seen_ts == ["ts-draft-token-55556666"]
    assert "ts-draft-token-55556666" not in r3.text


def test_llm_error_classification_propagates_specific_workflow_codes() -> None:
    from types import SimpleNamespace

    import pytest

    from finscope.agents.llm_nodes import _invoke_chat_completion
    from finscope.graph.errors import LLMRequestError
    from finscope.services.actions import ActionService
    from finscope.services.runtime_settings import (
        classify_llm_error,
        classify_llm_workflow_error_code,
        describe_research_error,
    )

    class _StatusErr(Exception):
        def __init__(self, message: str, status_code: int | None = None) -> None:
            super().__init__(message)
            self.status_code = status_code

    err_402 = _StatusErr("Error code: 402 - insufficient_balance_error", status_code=402)
    assert classify_llm_error(err_402)[0] == "insufficient_balance"
    assert classify_llm_workflow_error_code(err_402) == "llm_insufficient_balance"
    assert "余额不足" in describe_research_error("llm_insufficient_balance")[0]

    assert classify_llm_workflow_error_code(_StatusErr("unauthorized", status_code=401)) == "llm_auth_failed"
    assert classify_llm_workflow_error_code(_StatusErr("model not found", status_code=404)) == "llm_model_not_found"
    assert classify_llm_workflow_error_code(_StatusErr("rate limit", status_code=429)) == "llm_rate_limited"
    assert classify_llm_workflow_error_code(TimeoutError("request timed out")) == "llm_timeout"
    assert classify_llm_workflow_error_code(ConnectionError("connection reset")) == "llm_connection_failed"
    assert classify_llm_workflow_error_code(_StatusErr("bad gateway", status_code=502)) == "llm_provider_unavailable"

    class _FailingClient:
        chat = SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **_kwargs: (_ for _ in ()).throw(err_402),
            ),
        )

    with pytest.raises(LLMRequestError) as exc_info:
        _invoke_chat_completion(
            _FailingClient(),
            {"model": "deepseek-flash", "messages": [{"role": "user", "content": "hi"}]},
            stage="technical_analyst",
        )
    assert exc_info.value.error_code == "llm_insufficient_balance"
    assert ActionService._research_error_code(exc_info.value) == "llm_insufficient_balance"
