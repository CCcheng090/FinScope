"""Reading a frozen brief acknowledges only its matching completion notice."""

from finscope.storage import Notification


def test_opening_a_research_brief_marks_its_completion_notification_read(api_client, api_repository) -> None:
    stored = api_repository.add_notification(
        ts_code="600519.SH", category="research", title="深度研究简报已成功生成",
        body="已归档", dedupe_key="research-complete:run-7",
    )

    response = api_client.post("/api/v1/research-runs/run-7/notification/read")

    assert response.status_code == 200
    assert response.json()["data"] == {"notification_id": stored.notification_id, "changed": True}
    assert api_repository.list_notifications()[0].read_at is not None
