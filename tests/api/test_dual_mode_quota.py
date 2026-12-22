"""Cloud permissions and trial accounting using disposable SQLite and offline workers."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from finscope.services.actions import ActionOutcome
from finscope.services.agent_strategies import AgentStrategyService
from finscope.services.runtime_settings import decrypt_platform_secret, resolve_effective_settings
from finscope.services.strategy_shadow_diff import ScoringStrategyService
from finscope.storage.crypto import is_encrypted_secret
from finscope.workers.tasks import execute_research_job, recover_stale_research_jobs
from test_multi_tenant_isolation import _auth_header, _build_multi_tenant_env


AUTH = "/api/v1/auth"
OPS = "/api/v1/operations"
CONFIG = OPS + "/runtime-config"
RUN = "/api/v1/stocks/600519.SH/research-runs"
ASYNC = RUN + "?async_mode=true"


@pytest.fixture
def cloud(tmp_path):
    app, repo, settings = _build_multi_tenant_env(tmp_path)
    with TestClient(app) as client:
        admin = client.post(AUTH + "/login", json={
            "email": "admin@finscope.test", "password": "AdminPassword123!",
        }).json()["data"]
        assert admin["user"]["brief_quota"]["unlimited"]
        headers = _auth_header(admin["access_token"])
        invite = client.post(AUTH + "/invites", headers=headers,
                             json={"initial_brief_quota": 1}).json()["data"]
        assert invite["initial_brief_quota"] == 1
        session = client.post(AUTH + "/register", json={
            "email": "trial@example.test", "password": "TrialPassword123!", "invite_code": invite["code"],
        }).json()["data"]
        assert session["user"]["brief_quota"]["remaining"] == 1
        client.headers.update(_auth_header(session["access_token"]))
        yield client, headers, repo, settings, session["user"]["user_id"]


def test_platform_secrets_and_preferences(cloud):
    client, admin, repo, settings, uid = cloud
    repo.set_runtime_settings({"tushare_token": "legacy"})
    assert resolve_effective_settings(settings, repo, user_id=uid)[0].tushare_token == "legacy"
    repo.set_user_settings(uid, {"llm_model": "legacy", "llm_api_key": "old",
                                 "llm_enabled": "false", "llm_debate_rounds": "3"})
    secrets = {"tushare_token": "token-example", "llm_api_key": "key-example"}
    payload = dict(secrets, llm_enabled=True, llm_base_url="https://private.test",
                   llm_model="private-model", llm_debate_rounds=3)
    assert client.post(CONFIG, headers=admin, json=payload).status_code == 200
    stored, _ = repo.get_runtime_settings()
    for key, value in secrets.items():
        assert is_encrypted_secret(stored[key])
        assert decrypt_platform_secret(stored[key], settings=settings, key_name=key) == value
    assert client.app.state.settings.tushare_token == secrets["tushare_token"]
    response = client.get(CONFIG)
    config = response.json()["data"]
    assert config["llm_enabled"] and config["llm_debate_rounds"] == 2
    assert config["llm_api_key_source"] == "platform" and not config["llm_base_url"]
    assert not config["has_tushare_token"] and not config["presets"]
    assert config["tushare_token_masked"] is config["llm_api_key_masked"] is None
    assert not any(s in response.text for s in (*secrets.values(), "private-model", "private.test"))
    for rounds in (1, 2):
        result = client.post(CONFIG, json={"llm_debate_rounds": rounds})
        assert result.json()["data"]["llm_debate_rounds"] == rounds
    denied = client.post(CONFIG, json={"llm_debate_rounds": 3})
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "debate_rounds_restricted"
    for field, value in dict(payload, llm_enabled=False, clear_llm_api_key=True).items():
        if field != "llm_debate_rounds":
            denied = client.post(CONFIG, json={field: value})
            assert denied.status_code == 403 and denied.json()["error"]["code"] == "admin_required"


def test_strategy_redaction_and_write_guards(cloud):
    client, admin, repo, _, uid = cloud
    agents = OPS + "/agent-strategies"
    scores = OPS + "/scoring-strategies"
    pack = client.get(agents, headers=admin).json()["data"]["packs"][0]
    pack["pack_id"] = "legacy_custom"
    AgentStrategyService(repo, user_id=uid).import_pack(pack)
    spec = client.get(scores, headers=admin).json()["data"]["strategies"][0]
    spec["strategy_id"] = "legacy_score"
    ScoringStrategyService(repo).import_strategy(spec)
    for path, body in [
        (agents + "/import", {"pack": {}}), (agents + "/reset", {}),
        (agents + "/active", {"role_overrides": {}}), (agents + "/active", {"pack_id": "legacy_custom"}),
        (scores + "/import", {"strategy": {}}), (scores + "/activate", {"strategy_id": "legacy_score"}),
        (CONFIG + "/test-llm", {}), (CONFIG + "/test-tushare", {}),
    ]:
        denied = client.post(path, json=body)
        assert denied.status_code == 403 and denied.json()["error"]["code"] == "admin_required", path
    assert client.post(agents + "/active", json={"pack_id": "unknown"}).status_code == 422
    for response in (client.get(agents), client.post(agents + "/active", json={"pack_id": "momentum_catalyst"})):
        data = response.json()["data"]
        assert not data["can_export"] and data["ota_managed"] and not data["role_overrides"]
        for pack in data["packs"]:
            assert pack["builtin"]
            for role in pack["roles"].values():
                assert not role["methodology"] and not role["checklist"] and not role["optional_model_override"]
    for response in (client.get(scores), client.post(scores + "/activate", json={"strategy_id": "attention_v4_short_momentum"})):
        data = response.json()["data"]
        assert not data["can_customize"] and not data["registered_calculators"]
        for spec in data["strategies"]:
            assert spec["builtin"] and spec["weights"] and not spec["factors"] and not spec["rating_thresholds"]


def test_admin_and_concurrent_async_reservation(cloud, monkeypatch):
    client, admin, repo, settings, uid = cloud
    path = AUTH + f"/users/{uid}/quota"
    assert client.get(AUTH + "/users").status_code == 403
    listing = client.get(AUTH + "/users", headers=admin)
    assert len(listing.json()["data"]["items"]) == 2 and "password" not in listing.text
    assert client.post(AUTH + "/users/missing/quota", headers=admin, json={"delta": 1}).status_code == 404
    for bad in ({}, {"delta": 0}, {"delta": 1, "set_total": 0}):
        assert client.post(path, headers=admin, json=bad).status_code == 422
    for adjustment, total in [({"delta": 2}, 3), ({"delta": -1}, 2), ({"set_total": 1}, 1)]:
        result = client.post(path, headers=admin, json=adjustment)
        assert result.json()["data"]["brief_quota"]["remaining"] == total
    assert client.post(RUN.replace("600519", "999999")).status_code == 404
    assert client.post(RUN).json()["data"]["error_code"] == "llm_not_configured"
    assert repo.get_user_by_id(uid).brief_quota_remaining == 1
    service = SimpleNamespace(generate_research=lambda *a, **kw: ActionOutcome("research", "succeeded"))
    client.app.state.action_service = service
    monkeypatch.setattr("finscope.api.routers.actions.Thread", lambda **kw: SimpleNamespace(start=lambda: None))
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(client.post, [ASYNC, ASYNC]))
    ok, denied = sorted(responses, key=lambda r: r.status_code)
    assert ok.status_code == 200 and denied.status_code == 403
    assert denied.json()["error"]["code"] == "trial_quota_exhausted"
    job_id = ok.json()["data"]["details"]["job_id"]
    assert client.get(AUTH + "/me").json()["data"]["brief_quota"]["reserved"] == 1
    assert client.post(path, headers=admin, json={"set_total": 0}).status_code == 422
    execute_research_job(job_id=job_id, user_id=uid, ts_code="600519.SH", repository=repo,
                         settings=settings, action_service=service)
    assert not repo.settle_research_job_quota(job_id, outcome="refunded")
    assert repo.get_research_job(job_id).quota_state == "consumed"
    quota = client.post(AUTH + "/refresh").json()["data"]["user"]["brief_quota"]
    assert quota["used"] == 1 and quota["reserved"] == quota["remaining"] == 0


def test_failures_timeout_and_sync_success(cloud, monkeypatch):
    client, _, repo, _, uid = cloud
    job = repo.create_research_job_with_quota(
        job_id="expired", ts_code="600519.SH", name="test", user_id=uid,
        created_at=datetime.now() - timedelta(hours=1), max_active_jobs=2,
    )
    assert recover_stale_research_jobs(repo) == 1
    assert recover_stale_research_jobs(repo) == 0
    assert not repo.settle_research_job_quota(job.job_id, outcome="refunded")
    assert repo.get_research_job(job.job_id).quota_state == "refunded"
    service = SimpleNamespace(generate_research=lambda *a, **kw: ActionOutcome("research", "failed"))
    client.app.state.action_service = service
    assert client.post(RUN).json()["data"]["status"] == "failed"
    assert repo.get_user_by_id(uid).brief_quota_remaining == 1

    def fail(*args, **kwargs):
        raise RuntimeError("offline")

    service.generate_research = fail
    with pytest.raises(RuntimeError):
        client.post(RUN)
    monkeypatch.setattr("finscope.api.routers.actions.Thread", fail)
    with pytest.raises(RuntimeError):
        client.post(ASYNC)
    assert repo.count_active_research_jobs(user_id=uid) == 0
    assert repo.get_user_by_id(uid).brief_quota_remaining == 1
    service.generate_research = lambda code: ActionOutcome("research", "succeeded")
    assert client.post(RUN).status_code == 200
    assert client.post(RUN).status_code == 403
    with repo._connection() as conn:
        rows = conn.execute("SELECT reason, delta FROM brief_quota_ledger WHERE user_id = ?", (uid,)).fetchall()
        assert sum(row["delta"] for row in rows) == 0
        assert sum(row["reason"] == "refund" for row in rows) == 4


def test_local_owner_unlimited(api_client):
    assert api_client.get(AUTH + "/mode").json()["data"]["deployment_mode"] == "local"
    assert api_client.get(AUTH + "/me").json()["data"]["brief_quota"]["unlimited"]
    assert not api_client.get(CONFIG).json()["data"]["has_llm_api_key"]
    config = api_client.post(CONFIG, json={"llm_debate_rounds": 3}).json()["data"]
    assert config["can_manage_credentials"] and config["llm_debate_rounds"] == 3
    for path in ("/agent-strategies", "/scoring-strategies"):
        data = api_client.get(OPS + path).json()["data"]
        assert data["can_export"] and data["can_customize"] and not data["ota_managed"]


def test_worker_errors_and_celery_dispatch(cloud, monkeypatch):
    from dataclasses import replace
    from finscope.api.routers.actions import _run_async_research_job

    client, admin, repo, settings, uid = cloud

    def fail(*args, **kwargs):
        raise RuntimeError("broker unavailable")

    client.post(CONFIG, headers=admin, json={"llm_enabled": True, "llm_api_key": "offline"})
    client.app.state.settings = replace(client.app.state.settings, task_backend="celery")
    monkeypatch.setattr("finscope.workers.tasks.run_research_job_task.apply_async", fail)
    with pytest.raises(RuntimeError):
        client.post(ASYNC)
    assert repo.get_user_by_id(uid).brief_quota_remaining == 1
    for index, worker in enumerate((execute_research_job, _run_async_research_job, _run_async_research_job)):
        job = repo.create_research_job_with_quota(
            job_id=f"test-{index}", user_id=uid, ts_code="600519.SH", name="test", max_active_jobs=2,
        )
        service = SimpleNamespace(generate_research=fail)
        if index == 2:
            service.generate_research = lambda *a, **kw: ActionOutcome("research", "succeeded")
        worker(job_id=job.job_id, user_id=uid, ts_code=job.ts_code, repository=repo,
               action_service=service, **({"settings": settings} if index == 0 else {}))
        assert repo.get_research_job(job.job_id).quota_state == ("consumed" if index == 2 else "refunded")
        assert repo.get_user_by_id(uid).brief_quota_reserved == 0


def test_migration_roundtrip_and_sqlite_bootstrap(tmp_path):
    import runpy
    from pathlib import Path
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine
    from finscope.storage import SQLiteRepository

    path = tmp_path / "old.db"
    SQLiteRepository(path).close()
    migration = runpy.run_path(str(Path(__file__).resolve().parents[2] /
                                   "alembic/versions/0003_cloud_quota_and_dual_mode.py"))
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration["downgrade"]()
        migration["upgrade"]()
        migration["downgrade"]()
    engine.dispose()
    for _ in range(2):
        repo = SQLiteRepository(path)
        with repo._connection() as conn:
            conn.execute("SELECT brief_quota_total, brief_quota_used, brief_quota_reserved FROM users")
            conn.execute("SELECT quota_state FROM research_jobs")
            conn.execute("SELECT initial_brief_quota FROM invite_codes")
            conn.execute("SELECT entry_id FROM brief_quota_ledger")
        repo.close()


def test_live_account_overrides_unexpired_admin_token(cloud):
    client, admin, repo, _, uid = cloud
    account = repo.get_user_by_email("admin@finscope.test")
    quota = AUTH + f"/users/{uid}/quota"
    with repo._connection() as conn:
        conn.execute("UPDATE users SET role = 'user', display_name = 'updated' WHERE user_id = ?",
                     (account.user_id,))
        conn.commit()
    profile = client.get(AUTH + "/me", headers=admin).json()["data"]
    assert profile["role"] == "user" and profile["display_name"] == "updated"
    for path, body in ((CONFIG, {"llm_enabled": True}), (quota, {"delta": 1})):
        result = client.post(path, headers=admin, json=body)
        assert result.status_code == 403 and result.json()["error"]["code"] == "admin_required"
    with repo._connection() as conn:
        conn.execute("UPDATE users SET role = 'admin', is_active = 0 WHERE user_id = ?", (account.user_id,))
        conn.commit()
    for result in (
        client.post(CONFIG, headers=admin, json={"llm_enabled": True}),
        client.get(AUTH + "/me", headers=admin),
        client.post(quota, headers=admin, json={"delta": 1}),
    ):
        assert result.status_code == 403 and result.json()["error"]["code"] == "account_disabled"
    assert repo.get_user_by_id(uid).brief_quota_total == 1


@pytest.fixture
def offline_research(cloud, monkeypatch):
    from dataclasses import replace
    from unittest.mock import Mock
    from finscope.research.scoring import ResearchScorecard
    from finscope.services.actions import ActionService
    from test_multi_tenant_isolation import _seed_brief_for_user

    client, _, repo, settings, uid = cloud
    code = "600519.SH"
    # Reuse the validated test brief without seeding an archive in the account.
    with monkeypatch.context() as patch:
        capture = Mock()
        patch.setattr(repo, "save_scorecard_research_run", capture)
        _seed_brief_for_user(repo, user_id=uid, ts_code=code, name="贵州茅台")
    brief = capture.call_args.args[0]
    context = capture.call_args.kwargs["context"]
    repo.save_scorecards([ResearchScorecard.model_validate_json(context.scorecard_snapshot)])
    settings = replace(settings, llm_enabled=True, llm_api_key="offline-test")
    workflow = Mock()
    workflow.invoke.side_effect = lambda event, *a, **kw: brief.model_copy(update={"event": event})
    service = ActionService(repo, settings, user_id=uid, workflow_factory=lambda: workflow,
                            money_flow_collector=lambda *a, **kw: None)
    monkeypatch.setattr(service, "_enrich_stock_before_research", lambda entry: None)
    client.app.state.action_service = service
    return SimpleNamespace(client=client, repo=repo, uid=uid, code=code, workflow=workflow,
                           service=service, settings=settings)


def _reserved_job(env):
    job = env.repo.create_research_job_with_quota(
        job_id="atomic", user_id=env.uid, ts_code=env.code, name="贵州茅台", max_active_jobs=2,
    )
    return dict(job_id=job.job_id, user_id=env.uid, ts_code=env.code, repository=env.repo,
                settings=env.settings, action_service=env.service)


def _expire_running(env):
    env.repo.update_research_job("atomic", updated_at=datetime.now() - timedelta(hours=1))
    assert recover_stale_research_jobs(env.repo) == 1


def test_duplicate_delivery_and_notification_failure(offline_research, monkeypatch):
    from finscope.api.routers.actions import _run_async_research_job

    env = offline_research
    params = _reserved_job(env)
    duplicates = []
    original = env.workflow.invoke.side_effect

    def invoke(*args, **kwargs):
        duplicates.append(execute_research_job(**params))
        _run_async_research_job(**{k: v for k, v in params.items() if k != "settings"})
        return original(*args, **kwargs)

    env.workflow.invoke.side_effect = invoke
    observed = []

    def unavailable(**kwargs):
        observed.append(env.repo.get_research_job("atomic").quota_state)
        raise RuntimeError("notification unavailable")

    monkeypatch.setattr(env.repo, "add_notification", unavailable)
    result = execute_research_job(**params)
    assert result["status"] == "succeeded", result
    assert duplicates == [{"job_id": "atomic", "status": "running"}]
    assert execute_research_job(**params)["status"] == "succeeded"
    assert env.workflow.invoke.call_count == 1
    assert observed == ["consumed"]
    job = env.repo.get_research_job("atomic")
    assert job.notification_id is None and job.run_id == result["run_id"]
    assert [run.run_id for run in env.repo.list_scorecard_research_runs(user_id=env.uid)] == [job.run_id]
    assert env.repo.get_user_by_id(env.uid).brief_quota_used == 1


@pytest.mark.parametrize("during_enrichment", [True, False])
def test_recovery_blocks_late_archive(offline_research, monkeypatch, during_enrichment):
    env = offline_research
    params = _reserved_job(env)
    if during_enrichment:
        params["action_service"] = None
        monkeypatch.setattr("finscope.workers.tasks.ActionService", lambda *a, **kw: env.service)
        monkeypatch.setattr(env.service, "_enrich_stock_before_research", lambda entry: _expire_running(env))
    else:
        original = env.workflow.invoke.side_effect

        def delayed(*args, **kwargs):
            _expire_running(env)
            return original(*args, **kwargs)

        env.workflow.invoke.side_effect = delayed
    assert execute_research_job(**params)["status"] == "failed"
    assert env.workflow.invoke.call_count == (0 if during_enrichment else 1)
    assert env.repo.get_research_job("atomic").quota_state == "refunded"
    assert env.repo.list_scorecard_research_runs(user_id=env.uid) == []
    user = env.repo.get_user_by_id(env.uid)
    assert user.brief_quota_remaining == 1 and not user.brief_quota_used
    assert not env.repo.settle_research_job_quota("atomic", outcome="consumed")


@pytest.mark.parametrize("asynchronous", [False, True])
def test_archive_settlement_rollback(offline_research, asynchronous):
    env = offline_research
    with env.repo._connection() as conn:
        # Fail the second half of each transaction to prove the first half rolls back.
        if asynchronous:
            conn.execute('''CREATE TRIGGER reject_charge AFTER INSERT ON brief_quota_ledger
                            WHEN NEW.reason = 'consume'
                            BEGIN SELECT RAISE(ABORT, 'charge failed'); END''')
        else:
            conn.execute('''CREATE TRIGGER reject_archive AFTER INSERT ON research_runs
                            BEGIN SELECT RAISE(ABORT, 'archive failed'); END''')
        conn.commit()
    if asynchronous:
        assert execute_research_job(**_reserved_job(env))["status"] == "failed"
    else:
        assert env.client.post(RUN).json()["data"]["status"] == "failed"
    assert not env.repo.list_scorecard_research_runs(user_id=env.uid)
    assert env.repo.get_user_by_id(env.uid).brief_quota_remaining == 1
    with env.repo._connection() as conn:
        assert not conn.execute("SELECT 1 FROM brief_quota_ledger WHERE reason = 'consume'").fetchone()


def test_sync_notification_error_after_commit(offline_research, monkeypatch):
    env = offline_research
    observed = []

    def unavailable(**kwargs):
        observed.append(env.repo.get_user_by_id(env.uid).brief_quota_used)
        raise RuntimeError("notification unavailable")

    monkeypatch.setattr(env.repo, "add_notification", unavailable)
    result = env.client.post(RUN).json()["data"]
    assert result["status"] == "succeeded" and result["details"]["notification_id"] is None
    assert observed == [1]
    assert len(env.repo.list_scorecard_research_runs(user_id=env.uid)) == 1
    assert env.repo.get_user_by_id(env.uid).brief_quota_remaining == 0
