"""Unit & API tests for Phase 1: lifted token budgets, thinking-mode adapter, and truncation diagnostics."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from finscope.agents.llm_nodes import request_llm_assessment, request_llm_synthesis
from finscope.api.main import create_app
from finscope.config import Settings
from finscope.graph.live import LLMRuntimeConfig, LiveResearchWorkflow, resolve_thinking_extra_body
from finscope.models import EventType, SourceReference, StockEvent
from finscope.storage import SQLiteRepository


def _state():
    event = StockEvent(
        event_id="evt-p1",
        ts_code="600519.SH",
        name="贵州茅台",
        event_type=EventType.ANNOUNCEMENT,
        occurred_at=datetime(2026, 12, 10),
        trigger_reason="公告披露",
        source_ids=["source-1"],
    )
    source = SourceReference(
        source_id="source-1",
        source_type="announcement",
        title="公告",
        published_at=datetime(2026, 12, 10),
        excerpt="A" * 2400,
    )
    return {"event": event, "sources": {source.source_id: source}, "assessments": []}


def test_workflow_lifts_1400_and_2400_hidden_token_caps() -> None:
    dummy = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace()))
    wf = LiveResearchWorkflow(client=dummy, model="deepseek-v4-pro", max_tokens=16384)
    assert wf.max_tokens == 16384
    assert wf.analyst_max_tokens == 8192
    assert wf.debate_max_tokens == 16384
    assert wf.manager_max_tokens == 16384

    wf_default = LiveResearchWorkflow(client=dummy, model="deepseek-v4-pro", max_tokens=8192)
    assert wf_default.analyst_max_tokens == 4096
    assert wf_default.debate_max_tokens == 8192
    assert wf_default.manager_max_tokens == 8192


def test_resolve_thinking_extra_body_adapts_to_model_and_mode() -> None:
    assert resolve_thinking_extra_body(
        base_url="https://api.deepseek.com", model="deepseek-v4-pro", thinking_mode="auto",
    ) == {"thinking": {"type": "enabled"}}
    assert resolve_thinking_extra_body(
        base_url="https://api.deepseek.com", model="deepseek-flash", thinking_mode="auto",
    ) == {"thinking": {"type": "disabled"}}
    assert resolve_thinking_extra_body(
        base_url="https://api.deepseek.com", model="deepseek-flash", thinking_mode="enabled",
    ) == {"thinking": {"type": "enabled"}}
    assert resolve_thinking_extra_body(
        base_url="https://api.deepseek.com", model="deepseek-v4-pro", thinking_mode="disabled",
    ) == {"thinking": {"type": "disabled"}}
    # Non-DeepSeek endpoints stay clean
    assert resolve_thinking_extra_body(
        base_url="https://api.openai.com/v1", model="o3", thinking_mode="auto",
    ) is None
    # Legacy disable_thinking flag remains authoritative
    assert resolve_thinking_extra_body(
        base_url="https://api.deepseek.com", model="deepseek-v4-pro",
        thinking_mode="enabled", disable_thinking=True,
    ) == {"thinking": {"type": "disabled"}}


def test_finish_reason_length_is_classified_as_token_truncated_and_retried() -> None:
    class _TruncatingClient:
        def __init__(self) -> None:
            self.chat = SimpleNamespace(completions=self)
            self.calls: list[dict[str, object]] = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            choice = SimpleNamespace(
                message=SimpleNamespace(content='{"final_summary": "被截断的JSON'),
                finish_reason="length",
            )
            return SimpleNamespace(choices=[choice])

    client = _TruncatingClient()
    summary, assessment = request_llm_synthesis(
        client=client,
        model="deepseek-v4-pro",
        max_tokens=4096,
        state=_state(),
        request_extra_body={"thinking": {"type": "enabled"}},
    )
    assert summary.startswith("证据不足")
    assert len(client.calls) == 2
    assert "final_reason_code=token_truncated" in assessment.uncertainties
    # Attempt 2 automatically expands token limit and disables thinking to recover from truncation
    assert client.calls[0]["max_tokens"] == 4096
    assert client.calls[0]["extra_body"] == {"thinking": {"type": "enabled"}}
    assert client.calls[1]["max_tokens"] == 16384
    assert client.calls[1]["extra_body"] == {"thinking": {"type": "disabled"}}


def test_reasoning_endpoint_without_response_format_falls_back_cleanly() -> None:
    class _NoJsonModeClient:
        def __init__(self) -> None:
            self.chat = SimpleNamespace(completions=self)
            self.calls: list[dict[str, object]] = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            if "response_format" in kwargs:
                err = RuntimeError("response_format json_object is not supported by this reasoning model")
                setattr(err, "status_code", 400)
                raise err
            payload = {
                "summary": "推理模型成功输出。",
                "findings": [{"claim": "来源披露了公告。", "evidence_ids": ["S1"]}],
                "data_gaps": [],
                "uncertainties": [],
                "confidence": 0.8,
            }
            content = f"```json\n{json.dumps(payload, ensure_ascii=False)}\n```"
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=content), finish_reason="stop")]
            )

    client = _NoJsonModeClient()
    assessment = request_llm_assessment(
        client=client, model="deepseek-reasoner", max_tokens=8192,
        state=_state(), agent_name="technical_analyst", stance="neutral",
    )
    assert assessment.claims == ["来源披露了公告。"]
    assert len(client.calls) == 2
    assert "response_format" in client.calls[0]
    assert "response_format" not in client.calls[1]
    # Also confirm excerpt up to 2800 chars is preserved (not sliced at 1200)
    sent_payload = json.loads(client.calls[1]["messages"][1]["content"])
    assert len(sent_payload["sources"][0]["excerpt"]) == 2400


def test_runtime_config_auto_matches_token_limits_by_thinking_mode_and_debate_rounds(
    tmp_path: Path,
) -> None:
    from finscope.services.runtime_settings import (
        recommended_max_tokens,
        recommended_timeout_seconds,
    )

    assert recommended_max_tokens(model="deepseek-flash", thinking_mode="auto", debate_rounds=1) == 6144
    assert recommended_max_tokens(model="deepseek-flash", thinking_mode="auto", debate_rounds=2) == 8192
    assert recommended_max_tokens(model="deepseek-flash", thinking_mode="auto", debate_rounds=3) == 10240
    assert recommended_max_tokens(model="deepseek-flash", thinking_mode="enabled", debate_rounds=1) == 12288
    assert recommended_max_tokens(model="deepseek-flash", thinking_mode="enabled", debate_rounds=2) == 16384
    assert recommended_max_tokens(model="deepseek-flash", thinking_mode="enabled", debate_rounds=3) == 24576
    assert recommended_max_tokens(model="deepseek-v4-pro", thinking_mode="auto", debate_rounds=2) == 16384
    assert recommended_timeout_seconds(model="deepseek-flash", thinking_mode="enabled", debate_rounds=3) == 240.0

    db_path = tmp_path / "p1_cfg.sqlite3"
    repo = SQLiteRepository(db_path)
    # Even if a legacy low llm_max_tokens=4096 exists in SQLite, runtime config auto-matches safely
    repo.set_runtime_settings({"llm_max_tokens": "4096"})
    app = create_app(
        settings=Settings(environment="test", database_path=db_path, auto_warmup=False),
        repository=repo,
    )
    client = TestClient(app)

    res = client.post(
        "/api/v1/operations/runtime-config",
        json={
            "llm_model": "deepseek-flash",
            "llm_timeout_seconds": 180,
            "llm_thinking_mode": "enabled",
            "llm_debate_rounds": 3,
        },
    )
    assert res.status_code == 200
    data = res.json()["data"]
    assert data["llm_timeout_seconds"] == 180.0
    assert data["llm_max_tokens"] == 24576
    assert data["llm_thinking_mode"] == "enabled"
    assert data["llm_debate_rounds"] == 3
    assert app.state.settings.llm_max_tokens == 24576
    assert app.state.settings.llm_thinking_mode == "enabled"
    assert app.state.settings.llm_debate_rounds == 3

    # Switching back to fast disabled + 1 round automatically scales down to 6144
    res_fast = client.post(
        "/api/v1/operations/runtime-config",
        json={"llm_thinking_mode": "disabled", "llm_debate_rounds": 1},
    )
    assert res_fast.status_code == 200
    assert res_fast.json()["data"]["llm_max_tokens"] == 6144

    # Out-of-bounds rejected cleanly
    assert client.post(
        "/api/v1/operations/runtime-config", json={"llm_debate_rounds": 5},
    ).status_code == 422
