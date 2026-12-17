"""End-to-end multi-tenant isolation, RBAC, IDOR, BYOK encryption, and concurrency cap tests."""

from __future__ import annotations

from datetime import datetime
import secrets

from fastapi.testclient import TestClient

from finscope.api.main import create_app
from finscope.config import Settings
from finscope.data import DailyBar, Security
from finscope.models import (
    AgentAssessment,
    ResearchBrief,
    RiskLevel,
    SourceReference,
    StockEvent,
)
from finscope.research.scoring import (
    AttentionRating,
    IndustryKind,
    ResearchScorecard,
    ResearchStyle,
)
from finscope.services.auth import AuthService
from finscope.services.scorecard_research import build_scorecard_research_context
from finscope.storage import SQLiteRepository, ScreenerSnapshotRow
from finscope.storage.crypto import generate_master_key, is_encrypted_secret


def _seed_market_data(repo: SQLiteRepository) -> None:
    now = datetime(2026, 12, 15, 15, 0)
    sec_a = Security(ts_code="600519.SH", name="贵州茅台")
    sec_b = Security(ts_code="000001.SZ", name="平安银行")
    repo.upsert_securities([sec_a, sec_b])
    repo.upsert_security_directory([sec_a, sec_b])
    repo.upsert_sources([
        SourceReference(source_id="src-mkt", source_type="market", title="日线缓存", published_at=now),
    ])
    for code in ("600519.SH", "000001.SZ"):
        repo.upsert_daily_bars([
            DailyBar(
                ts_code=code, traded_at=now, open=100.0, high=102.0, low=99.0, close=101.0,
                volume=1_000_000, source_id="src-mkt",
            )
        ])
    repo.bulk_upsert_screener_snapshots([
        ScreenerSnapshotRow(
            ts_code="600519.SH",
            name="贵州茅台",
            industry_name="白酒",
            latest_price=1520.0,
            change_percent=1.2,
            turnover_rate=0.4,
            volume=1_000_000.0,
            amount=1_520_000_000.0,
            pe_ttm=22.5,
            pb=7.8,
            hot_rank=1,
            is_csi300=True,
            in_watchlist=False,
            score=76.5,
            rating="强烈看多",
            coverage_rate=1.0,
            hard_risk_triggered=False,
            risk_penalty=0.0,
            risk_label="未发现已验证硬风险熔断",
            risk_tone="uncovered",
            risk_qualified_wording="未发现已验证熔断项，不代表全部风险已核查。",
            reason="评分卡数据完整",
            data_gaps=(),
            as_of=now,
            updated_at=now,
            technical_score=78.0,
            fundamental_score=80.0,
            valuation_score=65.0,
            technical_rating="强烈看多",
        ),
        ScreenerSnapshotRow(
            ts_code="000001.SZ",
            name="平安银行",
            industry_name="银行",
            latest_price=11.5,
            change_percent=0.5,
            turnover_rate=0.6,
            volume=5_000_000.0,
            amount=57_500_000.0,
            pe_ttm=5.1,
            pb=0.55,
            hot_rank=2,
            is_csi300=True,
            in_watchlist=False,
            score=62.0,
            rating="看多",
            coverage_rate=1.0,
            hard_risk_triggered=False,
            risk_penalty=0.0,
            risk_label="未发现已验证硬风险熔断",
            risk_tone="uncovered",
            risk_qualified_wording="未发现已验证熔断项，不代表全部风险已核查。",
            reason="评分卡数据完整",
            data_gaps=(),
            as_of=now,
            updated_at=now,
            technical_score=60.0,
            fundamental_score=65.0,
            valuation_score=68.0,
            technical_rating="看多",
        ),
    ])


def _seed_brief_for_user(repo: SQLiteRepository, *, user_id: str, ts_code: str, name: str) -> str:
    now = datetime(2026, 12, 15, 16, 0)
    card = ResearchScorecard(
        ts_code=ts_code,
        as_of=now,
        style=ResearchStyle.BALANCED,
        industry_kind=IndustryKind.NON_FINANCIAL,
        policy_version="attention-v3",
        deep_research_eligible=True,
        score=76.5,
        base_score=76.5,
        rating=AttentionRating.STRONG_BULL,
        coverage_rate=1.0,
        hard_risk_triggered=False,
        risk_penalty=0.0,
        factor_scores={"technical": 78.0, "fundamental": 80.0, "valuation": 65.0},
        source_ids=("src-mkt",),
    )
    src = SourceReference(source_id="src-mkt", source_type="market", title="日线缓存", published_at=now)
    context = build_scorecard_research_context(repo, card, name)
    brief = ResearchBrief(
        brief_id=f"brief-{user_id}-{ts_code}",
        event=context.event,
        assessments=[
            AgentAssessment(
                agent_name="research_manager",
                stance="support",
                summary="证据完整。",
                claims=["趋势向好"],
                evidence_ids=[src.source_id],
                uncertainties=[],
                confidence=0.72,
            )
        ],
        final_summary=f"{user_id} 专属研究结论",
        risk_level=RiskLevel.LOW,
        evidence_completeness=1.0,
        action="monitor",
        generated_at=now,
    )
    return repo.save_scorecard_research_run(
        brief,
        context=context,
        model_name="deepseek-flash",
        prompt_version="debate-v3-r2",
        user_id=user_id,
    )


def _build_multi_tenant_env(tmp_path):
    db_path = tmp_path / "mt.sqlite3"
    settings = Settings(
        environment="test",
        database_path=db_path,
        app_version="test-mt",
        auth_required=True,
        jwt_secret=secrets.token_hex(32),
        master_encryption_key=generate_master_key(),
        cookie_secure=False,
        auto_warmup=False,
        max_concurrent_jobs_per_user=2,
        tushare_token="ts-platform-secret-9999",
    )
    repo = SQLiteRepository(db_path)
    _seed_market_data(repo)
    AuthService(repo, settings).create_admin_account(
        email="admin@finscope.test",
        password="AdminPassword123!",
        display_name="平台管理员",
    )
    app = create_app(settings=settings, repository=repo)
    return app, repo, settings


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_multi_tenant_auth_isolation_byok_encryption_rbac_and_idor(tmp_path) -> None:
    app, repo, _ = _build_multi_tenant_env(tmp_path)

    with TestClient(app) as admin_client, TestClient(app) as client_a, TestClient(app) as client_b:
        # 1. Public endpoints work without token; protected endpoints require 401
        mode_res = client_a.get("/api/v1/auth/mode")
        assert mode_res.status_code == 200
        assert mode_res.json()["data"]["auth_required"] is True

        assert client_a.get("/api/v1/operations/health").status_code == 200
        for protected in (
            "/api/v1/overview",
            "/api/v1/stocks/screener",
            "/api/v1/research-runs",
            "/api/v1/notifications",
            "/api/v1/operations/runtime-config",
            "/api/v1/auth/me",
        ):
            res = client_a.get(protected)
            assert res.status_code == 401, protected
            assert res.json()["error"]["code"] == "auth_required"

        # 2. Admin logs in and issues an invite code
        login_res = admin_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@finscope.test", "password": "AdminPassword123!"},
        )
        assert login_res.status_code == 200
        admin_token = login_res.json()["data"]["access_token"]
        assert "finscope_refresh" in admin_client.cookies

        invite_res = admin_client.post(
            "/api/v1/auth/invites",
            headers=_auth_header(admin_token),
            json={"max_uses": 2, "expires_days": 30, "note": "内测隔离测试"},
        )
        assert invite_res.status_code == 200
        invite_code = invite_res.json()["data"]["code"]

        # 3. User A & User B register with the invite code
        reg_a = client_a.post(
            "/api/v1/auth/register",
            json={
                "email": "usera@finscope.test",
                "password": "UserAPassword123!",
                "display_name": "研究员甲",
                "invite_code": invite_code,
            },
        )
        assert reg_a.status_code == 200
        token_a = reg_a.json()["data"]["access_token"]
        user_a_id = reg_a.json()["data"]["user"]["user_id"]

        reg_b = client_b.post(
            "/api/v1/auth/register",
            json={
                "email": "userb@finscope.test",
                "password": "UserBPassword123!",
                "display_name": "研究员乙",
                "invite_code": invite_code,
            },
        )
        assert reg_b.status_code == 200
        token_b = reg_b.json()["data"]["access_token"]
        user_b_id = reg_b.json()["data"]["user"]["user_id"]

        # 4. Watchlist & Screener isolation
        assert client_a.post(
            "/api/v1/stocks/watchlist",
            headers=_auth_header(token_a),
            json={"ts_code": "600519.SH", "name": "贵州茅台"},
        ).status_code == 200
        assert client_b.post(
            "/api/v1/stocks/watchlist",
            headers=_auth_header(token_b),
            json={"ts_code": "000001.SZ", "name": "平安银行"},
        ).status_code == 200

        scr_a = client_a.get("/api/v1/stocks/screener?scope=watchlist", headers=_auth_header(token_a)).json()["data"]
        scr_b = client_b.get("/api/v1/stocks/screener?scope=watchlist", headers=_auth_header(token_b)).json()["data"]
        assert [row["ts_code"] for row in scr_a["items"]] == ["600519.SH"]
        assert scr_a["summary"]["watchlist_count"] == 1
        assert [row["ts_code"] for row in scr_b["items"]] == ["000001.SZ"]
        assert scr_b["summary"]["watchlist_count"] == 1

        wb_a = client_a.get("/api/v1/stocks/600519.SH/workbench", headers=_auth_header(token_a)).json()["data"]
        wb_b = client_b.get("/api/v1/stocks/600519.SH/workbench", headers=_auth_header(token_b)).json()["data"]
        assert wb_a["identity"]["enabled"] is True
        assert wb_b["identity"]["enabled"] is False

        # 5. Pure BYOK encryption & isolation + Tushare hidden from regular users
        cfg_a_before = client_a.get("/api/v1/operations/runtime-config", headers=_auth_header(token_a)).json()["data"]
        assert cfg_a_before["has_llm_api_key"] is False
        assert cfg_a_before["has_tushare_token"] is False
        assert cfg_a_before["tushare_token_masked"] is None

        admin_cfg = admin_client.get("/api/v1/operations/runtime-config", headers=_auth_header(admin_token)).json()["data"]
        assert admin_cfg["has_tushare_token"] is True
        assert admin_cfg["tushare_token_masked"] == "ts-p****9999"

        save_a = client_a.post(
            "/api/v1/operations/runtime-config",
            headers=_auth_header(token_a),
            json={"llm_enabled": True, "llm_api_key": "sk-user-a-secret-1111", "llm_model": "deepseek-flash"},
        )
        assert save_a.status_code == 200
        assert save_a.json()["data"]["llm_api_key_masked"] == "sk-u****1111"
        assert save_a.json()["data"]["llm_api_key_source"] == "saved"

        save_b = client_b.post(
            "/api/v1/operations/runtime-config",
            headers=_auth_header(token_b),
            json={"llm_enabled": True, "llm_api_key": "sk-user-b-secret-2222", "llm_model": "qwen-plus"},
        )
        assert save_b.status_code == 200
        assert save_b.json()["data"]["llm_api_key_masked"] == "sk-u****2222"

        # Verify keys are AES-256-GCM encrypted at rest in user_settings
        raw_a, _ = repo.get_user_settings(user_a_id)
        raw_b, _ = repo.get_user_settings(user_b_id)
        assert is_encrypted_secret(raw_a["llm_api_key"])
        assert is_encrypted_secret(raw_b["llm_api_key"])
        assert "sk-user-a" not in raw_a["llm_api_key"]
        assert "sk-user-b" not in raw_b["llm_api_key"]

        # Re-read confirms zero cross-user leakage
        assert client_a.get("/api/v1/operations/runtime-config", headers=_auth_header(token_a)).json()["data"]["llm_model"] == "deepseek-flash"
        assert client_b.get("/api/v1/operations/runtime-config", headers=_auth_header(token_b)).json()["data"]["llm_model"] == "qwen-plus"

        # 6. Admin-only RBAC guards return 403 for ordinary users
        for method, path, body in (
            ("GET", "/api/v1/auth/invites", None),
            ("POST", "/api/v1/auth/invites", {"max_uses": 1}),
            ("POST", "/api/v1/operations/runtime-config", {"tushare_token": "hijack"}),
            ("POST", "/api/v1/operations/runtime-config/test-tushare", {}),
            ("POST", "/api/v1/operations/warmup", None),
            ("POST", "/api/v1/operations/scoring-strategies/import", {"strategy": {}, "activate": False}),
            ("POST", "/api/v1/scans/cache", None),
        ):
            r = client_a.request(method, path, headers=_auth_header(token_a), json=body)
            assert r.status_code == 403, f"{method} {path} -> {r.status_code}"
            assert r.json()["error"]["code"] == "admin_required"

        # 7. Agent strategy pack & scoring strategy selection are isolated per user
        assert client_a.post(
            "/api/v1/operations/agent-strategies/active",
            headers=_auth_header(token_a),
            json={"pack_id": "momentum_catalyst"},
        ).status_code == 200
        assert client_a.get("/api/v1/operations/agent-strategies", headers=_auth_header(token_a)).json()["data"]["active_pack_id"] == "momentum_catalyst"
        assert client_b.get("/api/v1/operations/agent-strategies", headers=_auth_header(token_b)).json()["data"]["active_pack_id"] == "institutional_balanced"

        assert client_a.post(
            "/api/v1/operations/scoring-strategies/activate",
            headers=_auth_header(token_a),
            json={"strategy_id": "attention_v4_short_momentum"},
        ).status_code == 200
        assert client_a.get("/api/v1/operations/scoring-strategies", headers=_auth_header(token_a)).json()["data"]["active_strategy_id"] == "attention_v4_short_momentum"
        assert client_b.get("/api/v1/operations/scoring-strategies", headers=_auth_header(token_b)).json()["data"]["active_strategy_id"] == "attention_v4_a_share_balanced"

        # 8. IDOR isolation on briefs, jobs, SSE stream, and notifications
        run_a = _seed_brief_for_user(repo, user_id=user_a_id, ts_code="600519.SH", name="贵州茅台")
        job_a = repo.create_research_job(job_id="job-user-a-001", ts_code="600519.SH", name="贵州茅台", user_id=user_a_id)
        repo.update_research_job(job_a.job_id, status="succeeded", stage="completed", run_id=run_a)
        notice_a = repo.add_notification(
            ts_code="600519.SH", category="research", title="甲的通知", body="仅甲可见", user_id=user_a_id,
        )

        # User A sees own brief, job, stream, notification
        assert client_a.get(f"/api/v1/research-runs/{run_a}", headers=_auth_header(token_a)).status_code == 200
        assert client_a.get(f"/api/v1/research-runs/jobs/{job_a.job_id}", headers=_auth_header(token_a)).status_code == 200
        stream_a = client_a.get(f"/api/v1/research-runs/jobs/{job_a.job_id}/stream", headers=_auth_header(token_a))
        assert stream_a.status_code == 200
        assert "event: job" in stream_a.text
        assert '"status": "succeeded"' in stream_a.text

        # User B gets empty lists and 404 on every direct IDOR probe
        assert client_b.get("/api/v1/research-runs", headers=_auth_header(token_b)).json()["data"]["items"] == []
        assert client_b.get(f"/api/v1/research-runs/{run_a}", headers=_auth_header(token_b)).status_code == 404
        assert client_b.delete(f"/api/v1/research-runs/{run_a}", headers=_auth_header(token_b)).status_code == 404
        assert client_b.get(f"/api/v1/research-runs/jobs/{job_a.job_id}", headers=_auth_header(token_b)).status_code == 404
        assert client_b.get(f"/api/v1/research-runs/jobs/{job_a.job_id}/stream", headers=_auth_header(token_b)).status_code == 404
        assert client_b.post(f"/api/v1/notifications/{notice_a.notification_id}/read", headers=_auth_header(token_b)).status_code == 404

        # 9. Concurrent job cap (max 2 active per user -> 3rd returns 429)
        repo.create_research_job(job_id="active-a-1", ts_code="600519.SH", name="贵州茅台", user_id=user_a_id)
        repo.create_research_job(job_id="active-a-2", ts_code="000001.SZ", name="平安银行", user_id=user_a_id)
        cap_res = client_a.post(
            "/api/v1/stocks/600519.SH/research-runs?async_mode=true",
            headers=_auth_header(token_a),
        )
        assert cap_res.status_code == 429
        assert cap_res.json()["error"]["code"] == "too_many_active_jobs"

        # 10. Refresh cookie rotation & logout
        ref_res = client_a.post("/api/v1/auth/refresh")
        assert ref_res.status_code == 200
        assert ref_res.json()["data"]["access_token"] != token_a

        logout_res = client_a.post("/api/v1/auth/logout")
        assert logout_res.status_code == 200
        assert client_a.post("/api/v1/auth/refresh").status_code == 401
