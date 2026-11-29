"""Notification mutation contracts remain explicit and idempotent."""

from __future__ import annotations


def test_mark_notification_read_is_idempotent(api_client, api_repository) -> None:
    notification = api_repository.add_notification(
        ts_code="600519.SH", category="candidate", title="候选", body="本地提醒"
    )

    first = api_client.post(f"/api/v1/notifications/{notification.notification_id}/read")
    second = api_client.post(f"/api/v1/notifications/{notification.notification_id}/read")

    assert first.status_code == second.status_code == 200
    assert first.json()["data"]["changed"] is True
    assert second.json()["data"]["changed"] is False


def test_mark_notification_read_has_safe_404_and_read_all_is_idempotent(api_client) -> None:
    missing = api_client.post("/api/v1/notifications/missing/read")
    first = api_client.post("/api/v1/notifications/read-all")
    second = api_client.post("/api/v1/notifications/read-all")

    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "not_found"
    assert first.status_code == second.status_code == 200
    assert first.json()["data"]["changed_count"] == second.json()["data"]["changed_count"] == 0
