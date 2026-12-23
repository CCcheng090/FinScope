"""Offline R1 timing, accounting and event stream contracts."""
import importlib.util
import json
import logging
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from finscope.agents.llm_nodes import _invoke_chat_completion
from finscope.api.deps import get_redis
from finscope.graph.live import LiveResearchWorkflow
from finscope.services.actions import ActionService
from finscope.services.research_telemetry import emit_research_timing, register_telemetry_sink
from finscope.workers.tasks import execute_research_job
from test_dual_mode_quota import RUN, _expire_running, _reserved_job, cloud, offline_research


@pytest.fixture
def events():
    records = []
    with register_telemetry_sink(records.append):
        yield records


def select(events, name):
    return [e for e in events if e["event_type"] == name]


@pytest.mark.parametrize("degradation", [None, "executive_brief", "debate_verdict", "synthesis"])
def test_worker_timeline(offline_research, events, monkeypatch, degradation):
    env = offline_research
    # The test tree is not a package. Load the existing deterministic chat fixture
    # without depending on pytest collecting tests outside tests/api.
    path = Path(__file__).parents[1] / "test_adversarial_debate_graph.py"
    spec = importlib.util.spec_from_file_location("debate_fixture", path)
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    barrier = Barrier(3)

    class Client(fixture._AdversarialClient):
        def create(self, **kwargs):
            role = json.loads(kwargs["messages"][-1]["content"]).get("role", "research_manager")
            if role.endswith("_analyst"):
                barrier.wait(timeout=5)
            response = super().create(**kwargs)
            message = response.choices[0].message
            payload = json.loads(message.content)
            if "final_summary" in payload and degradation:
                payload[degradation] = {"invalid": True}
                message.content = "{}" if degradation == "synthesis" else json.dumps(payload)
            return response

    workflow = LiveResearchWorkflow(client=Client(), model="offline", max_tokens=16384,
                                    strategy_version="offline-v1")
    _, sources = fixture._event_and_sources()
    env.repo.upsert_sources(sources)
    card = env.repo.list_latest_scorecards()[0]
    env.repo.save_scorecards([card.model_copy(update={
        "source_ids": tuple(source.source_id for source in sources),
    })])
    env.workflow.invoke.side_effect = workflow.invoke
    service = env.service
    monkeypatch.setattr(service, "_enrich_stock_before_research",
                        ActionService._enrich_stock_before_research.__get__(service))
    for method in ("_refresh_daily", "_refresh_financial", "_refresh_market_facts",
                   "_refresh_soft_risk_facts", "_recalculate_refreshed_scorecard", "_sync_single_screener_row"):
        monkeypatch.setattr(service, method, lambda *a, **kw: None)
    result = execute_research_job(**_reserved_job(env))
    assert result["status"] == "succeeded", result
    assert {e["job_id"] for e in events} == {"atomic"}
    names = [e["event_type"] for e in events]
    assert names[:3] == ["job_claimed", "enrichment_summary", "context_built"]
    assert names[-3:] == ["workflow_completed", "archive_committed", "job_completed"]
    assert events[-2]["strategy_version"]
    assert events[-2]["notification_ok"] and events[-1]["status"] == "succeeded"
    assert events[-1]["total_exec_ms"] >= events[-1]["publish_ms"] >= 0
    assert events[0]["queue_wait_ms"] >= 0
    assert events[0]["deployment_mode"] == "cloud" and events[0]["requested_debate_rounds"] == 2
    assert set(events[1]["domains"]) == {"daily", "financial", "market", "soft_risk"}
    assert all(domain["duration_ms"] >= 0 for domain in events[1]["domains"].values())
    stages = select(events, "workflow_stage_completed")
    assert [e["stage"] for e in stages] == [
        "analysts_stage", "debate_round_1", "debate_round_2", "synthesis_stage", "audit_stage",
    ]
    branches = [e for e in select(events, "workflow_branch_completed") if e["stage"] == "analysts_stage"]
    assert len(branches) == 3
    assert stages[0]["wall_duration_ms"] < sum(e["duration_ms"] for e in branches)
    assert [e["completed_round"] for e in select(events, "debate_moderator_decision")] == [1, 2]
    calls = select(events, "llm_call_completed")
    assert calls and all(e["strategy_version"] == "offline-v1" and e["role"] for e in calls)
    assert all(e[k] is None for e in calls for k in ("input_tokens", "output_tokens", "total_tokens"))
    last = select(events, "llm_validation_outcome")[-1]
    assert last["degraded_fields"] == ([degradation] if degradation else [])
    assert last["attempt"] == (2 if degradation else 1)


def test_failure_and_redaction(offline_research, events, caplog):
    env = offline_research
    secret = "sk-secret Bearer hidden example@example.test excerpt raw_exception"
    env.workflow.invoke.side_effect = RuntimeError(secret)
    with caplog.at_level(logging.INFO, logger="finscope.research.telemetry"):
        emit_research_timing("llm_call_completed", model=secret, email=secret, token=secret,
                             authorization=secret, password=secret, api_key=secret,
                             excerpt=secret, prompt=secret, error_category=secret)
        assert execute_research_job(**_reserved_job(env))["status"] == "failed"
    assert "job_completed" in caplog.text
    for piece in secret.split():
        assert piece not in caplog.text + json.dumps(events)
    assert events[-1]["status"] == "failed" and events[-1]["error_code"] == "research_failed"
    assert env.repo.get_research_job("atomic").quota_state == "refunded"


def test_stale_recovery(offline_research, events):
    env = offline_research
    original = env.workflow.invoke.side_effect

    def expire(*args, **kwargs):
        _expire_running(env)
        return original(*args, **kwargs)

    env.workflow.invoke.side_effect = expire
    execute_research_job(**_reserved_job(env))
    assert [e["event_type"] for e in events] == [
        "job_claimed", "context_built", "job_stale_recovered", "job_completed",
    ]
    assert events[-2]["job_id"] == "atomic" and events[-1]["error_code"] == "llm_timeout"
    assert env.repo.get_research_job("atomic").quota_state == "refunded"


def test_broken_handler_sync(offline_research, events, caplog):
    env = offline_research
    logger = logging.getLogger("finscope.research.telemetry")
    handler = logging.Handler()
    handler.emit = Mock(side_effect=RuntimeError("sink down"))
    logger.addHandler(handler)
    try:
        with caplog.at_level(logging.INFO, logger=logger.name):
            assert env.client.post(RUN).status_code == 200
    finally:
        logger.removeHandler(handler)
    assert handler.emit.called and events[-1]["status"] == "succeeded"
    assert len({e["sync_ref"] for e in events}) == 1 and events[0]["sync_ref"]
    assert env.repo.get_user_by_id(env.uid).brief_quota_used == 1
    assert len(env.repo.list_scorecard_research_runs(user_id=env.uid)) == 1


@pytest.mark.parametrize("usage", [dict(prompt_tokens=3, completion_tokens=4, total_tokens=7),
                                   SimpleNamespace(input_tokens=3, output_tokens=4, total_tokens=7)])
def test_usage_and_json_retry(events, usage):
    client = Mock()
    response = SimpleNamespace(usage=usage, choices=[SimpleNamespace(
        message=SimpleNamespace(content="{}"), finish_reason="stop")])
    client.chat.completions.create.side_effect = [ValueError("response_format"), response]
    _invoke_chat_completion(client, {"response_format": {}, "model": "offline"}, stage="assessment")
    assert [events[0][k] for k in ("input_tokens", "output_tokens", "total_tokens")] == [3, 4, 7]
    assert events[0]["json_fallback_used"]


STREAM = "/api/v1/research-runs/jobs/{}/stream"


def test_stream_access(cloud):
    client, admin, repo, _, uid = cloud
    repo.create_research_job(job_id="private", user_id=uid, ts_code="600519.SH", name="stock")
    url = STREAM.format("private")
    assert client.get(url, headers=admin).status_code == 404
    with repo._connection() as conn:
        conn.execute("UPDATE users SET is_active=0 WHERE user_id=?", (uid,))
        conn.commit()
    assert client.get(url).status_code == 403
    del client.headers["Authorization"]
    assert client.get(url).status_code == 401


def test_stream_twenty_terminal_events_and_redis_failure(cloud):
    client, _, repo, _, uid = cloud
    redis = Mock()
    client.app.dependency_overrides[get_redis] = lambda: redis
    for i in range(20):
        job_id = f"stream-{i}"
        repo.create_research_job(job_id=job_id, user_id=uid, ts_code="600519.SH", name="stock")
        pubsub = Mock()
        redis.subscribe_job_events.return_value = pubsub
        status = "failed" if i % 2 else "succeeded"

        def receive(timeout):
            assert timeout == 1
            if pubsub.get_message.call_count == 1:
                assert repo.claim_research_job(job_id, user_id=uid, ts_code="600519.SH")
                return {"type": "message", "data": json.dumps({
                    "status": "running", "stage": "enriching", "job_id": job_id,
                })}
            if i == 1:
                repo.update_research_job(job_id, status="failed", stage="failed", error_code="llm_timeout")
                raise ConnectionError("redis down")
            repo.update_research_job(job_id, status=status, stage=status)
            return {"type": "message", "data": json.dumps({
                "status": status,
                "stage": status, "job_id": job_id,
            })}

        pubsub.get_message.side_effect = receive
        response = client.get(STREAM.format(job_id))
        assert response.status_code == 200
        assert response.text.count("event: job") == 3
        data = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert [e["status"] for e in data] == ["queued", "running", status]
        assert {e["job_id"] for e in data} == {job_id}
        pubsub.close.assert_called_once()
        assert pubsub.get_message.call_count == 2


def test_redis_cannot_forge_terminal_job_or_leak_another_user(cloud, monkeypatch):
    client, _, repo, _, uid = cloud
    job_id = "scoped-wakeup"
    repo.create_research_job(job_id=job_id, user_id=uid, ts_code="600519.SH", name="stock")
    redis = Mock()
    client.app.dependency_overrides[get_redis] = lambda: redis
    pubsub = redis.subscribe_job_events.return_value
    reads = []
    original = type(repo).get_research_job

    def read(self, job_id, *, user_id=None):
        reads.append((job_id, user_id))
        return original(self, job_id, user_id=user_id)

    monkeypatch.setattr(type(repo), "get_research_job", read)

    def wake(timeout):
        if pubsub.get_message.call_count == 1:
            return {"type": "message", "data": json.dumps({
                "job_id": "another-user", "status": "succeeded", "stage": "succeeded",
                "run_id": "forged", "extra": "private",
            })}
        repo.update_research_job(job_id, status="failed", stage="failed", error_code="llm_timeout")
        return {"type": "message", "data": b"invalid JSON"}

    pubsub.get_message.side_effect = wake
    response = client.get(STREAM.format(job_id))
    data = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert [e["status"] for e in data] == ["queued", "failed"]
    assert all(e["job_id"] == job_id and "extra" not in e for e in data)
    assert data[-1]["error_code"] == "llm_timeout" and "forged" not in response.text
    assert reads == [(job_id, uid)] * 3
    pubsub.close.assert_called_once()


def test_thread_and_duplicate_delivery(offline_research, events):
    from finscope.api.routers.actions import _run_async_research_job
    from threading import Thread

    env = offline_research
    redis = Mock()
    params = _reserved_job(env)
    thread = Thread(target=_run_async_research_job, kwargs={**params, "redis": redis})
    thread.start()
    thread.join(timeout=10)
    assert not thread.is_alive()
    assert events[0]["backend"] == "thread" and events[0]["claim_result"] == "claimed"
    assert events[-1]["status"] == "succeeded" and events[-1]["publish_ms"] > 0
    assert {e["job_id"] for e in events} == {"atomic"}
    redis.publish_job_event.assert_called_once()
    execute_research_job(**params)
    assert events[-1]["claim_result"] == "skipped_duplicate"
    assert len(select(events, "job_completed")) == 1
    assert env.repo.get_user_by_id(env.uid).brief_quota_used == 1


def test_provider_failure_is_classified(events):
    from finscope.graph.errors import LLMRequestError

    client = Mock()
    client.chat.completions.create.side_effect = TimeoutError("timeout raw_exception")
    with pytest.raises(LLMRequestError):
        _invoke_chat_completion(client, {"model": "offline"}, stage="assessment")
    assert events[0]["error_category"] == "llm_timeout"
    assert "raw_exception" not in json.dumps(events)


def test_notification_failure_is_not_a_refund(offline_research, events, monkeypatch):
    env = offline_research
    monkeypatch.setattr(env.repo, "add_notification", Mock(side_effect=RuntimeError("offline")))
    result = execute_research_job(**_reserved_job(env))
    assert result["status"] == "succeeded"
    archive, = select(events, "archive_committed")
    assert archive["notification_ok"] is False
    assert env.repo.get_research_job("atomic").quota_state == "consumed"


def test_debate_diagnostics_are_allowlisted(events, caplog):
    secret = "sk-secret-model-output-C999"
    with caplog.at_level(logging.INFO, logger="finscope.research.telemetry"):
        emit_research_timing(
            "llm_validation_outcome", role="bear_researcher", debate_stage="opening", debate_round=1,
            validation_code="missing_required_source", item_index=0, required_count=2, missing_count=1,
            exhausted=True, outcome="invalid_output", degraded_fields=["assessment"], prompt=secret,
            raw_response=secret, exception=secret, source_text=secret,
        )
        emit_research_timing(
            "debate_moderator_decision", bull_valid_count=1, bear_valid_count=0,
            stop_detail="invalid_output", affected_roles=["bear_researcher", secret],
            debate_complete=False, last_complete_round=0,
        )
        emit_research_timing("debate_adjudication_audited", debate_complete=False,
                             restricted_issue_count=2, stop_detail="invalid_output")
        emit_research_timing("llm_validation_outcome", validation_code=secret, debate_stage=secret,
                             item_index=-1, degraded_fields=[])
    failed, decision, audit, rejected = events
    assert failed["validation_code"] == "missing_required_source" and failed["exhausted"]
    assert (failed["item_index"], failed["required_count"], failed["missing_count"]) == (0, 2, 1)
    assert decision["affected_roles"] == ["bear_researcher"] and decision["bear_valid_count"] == 0
    assert audit["restricted_issue_count"] == 2 and audit["debate_complete"] is False
    assert rejected["validation_code"] is rejected["item_index"] is rejected["debate_stage"] is None
    assert secret not in caplog.text + json.dumps(events)
    assert "missing_required_source" in caplog.text
