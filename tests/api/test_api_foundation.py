"""Public contract tests for the read-only API foundation."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

def test_health_returns_safe_local_cache_status(api_client) -> None:
    response = api_client.get("/api/v1/operations/health")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    payload = response.json()
    assert payload["error"] is None
    assert payload["data"] == {
        "schema_ready": True,
        "daily_bar_count": 0,
        "latest_cache_at": None,
        "latest_scheduled_scan": None,
        "state": "no_cache",
        "app_version": "test-version",
    }
    rendered = response.text.lower()
    assert "database_path" not in rendered
    assert "prompt" not in rendered
    assert "api_key" not in rendered


def test_api_allows_only_local_vite_origin(api_client) -> None:
    allowed = api_client.options(
        "/api/v1/operations/health",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )
    blocked = api_client.options(
        "/api/v1/operations/health",
        headers={
            "Origin": "https://untrusted.example",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert allowed.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert allowed.headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in blocked.headers


def test_unknown_path_uses_safe_chinese_error_envelope(api_client) -> None:
    response = api_client.get("/api/v1/not-a-real-endpoint")

    assert response.status_code == 404
    assert response.json() == {
        "data": None,
        "error": {"code": "not_found", "message": "请求的资源不存在"},
    }


def test_unhandled_route_error_has_safe_no_store_response(api_client) -> None:
    @api_client.app.get("/api/v1/test-unhandled-error")
    def test_unhandled_error_route() -> None:
        raise RuntimeError("internal path and credential-like detail must stay private")

    with TestClient(api_client.app, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/test-unhandled-error")

    assert response.status_code == 500
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "data": None,
        "error": {"code": "internal_error", "message": "服务暂时不可用"},
    }
    assert "credential-like" not in response.text


def test_unhandled_route_error_keeps_cors_for_allowed_vite_origin(api_client) -> None:
    @api_client.app.get("/api/v1/test-unhandled-cors-error")
    def test_unhandled_cors_error_route() -> None:
        raise RuntimeError("must be converted to a safe response")

    with TestClient(api_client.app, raise_server_exceptions=False) as client:
        response = client.get(
            "/api/v1/test-unhandled-cors-error",
            headers={"Origin": "http://localhost:5173"},
        )

    assert response.status_code == 500
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.json() == {
        "data": None,
        "error": {"code": "internal_error", "message": "服务暂时不可用"},
    }


def test_importing_api_module_does_not_create_default_database(tmp_path) -> None:
    database_path = tmp_path / "must-not-be-created-on-import.sqlite3"
    project_root = Path(__file__).resolve().parents[2]
    environment = os.environ.copy()
    environment["FINSCOPE_DATABASE_PATH"] = str(database_path)
    environment["PYTHONPATH"] = str(project_root / "src") + os.pathsep + environment.get("PYTHONPATH", "")

    completed = subprocess.run(
        [sys.executable, "-c", "import finscope.api.main"],
        cwd=project_root,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert not database_path.exists()


def test_spa_static_serving_falls_back_to_index_and_keeps_api_404(tmp_path) -> None:
    from finscope.api.main import create_app
    from finscope.config import Settings
    from finscope.storage import SQLiteRepository

    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>FinScope SPA</body></html>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('finscope');", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("private", encoding="utf-8")

    db_path = tmp_path / "spa.sqlite3"
    app = create_app(
        settings=Settings(database_path=db_path, app_version="test-version"),
        repository=SQLiteRepository(db_path),
        static_dir=dist_dir,
    )
    with TestClient(app) as client:
        root_resp = client.get("/")
        assert root_resp.status_code == 200
        assert "FinScope SPA" in root_resp.text

        route_resp = client.get("/stocks/600519.SH")
        assert route_resp.status_code == 200
        assert "FinScope SPA" in route_resp.text

        asset_resp = client.get("/assets/app.js")
        assert asset_resp.status_code == 200
        assert "console.log('finscope');" in asset_resp.text

        traversal_resp = client.get("/../secret.txt")
        assert traversal_resp.status_code == 200
        assert "private" not in traversal_resp.text

        api_missing = client.get("/api/v1/not-a-real-endpoint")
        assert api_missing.status_code == 404
        assert api_missing.json() == {
            "data": None,
            "error": {"code": "not_found", "message": "请求的资源不存在"},
        }
