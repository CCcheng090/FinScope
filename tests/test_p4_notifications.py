from __future__ import annotations

import pytest

from finscope.storage import SQLiteRepository


def test_mark_all_notifications_read_is_idempotent_and_only_marks_unread_rows(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "notifications.sqlite3")
    first = repository.add_notification(
        ts_code="600519.SH", category="candidate", title="one", body="body"
    )
    repository.add_notification(
        ts_code="000001.SZ", category="candidate", title="two", body="body"
    )
    repository.mark_notification_read(first.notification_id)

    assert repository.mark_all_notifications_read() == 1
    assert repository.mark_all_notifications_read() == 0
    assert repository.list_notifications(unread_only=True) == []


def test_mark_notification_read_is_idempotent_for_an_existing_notification(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "notifications.sqlite3")
    notification = repository.add_notification(
        ts_code="600519.SH", category="candidate", title="one", body="body"
    )

    assert repository.mark_notification_read(notification.notification_id) is True
    assert repository.mark_notification_read(notification.notification_id) is False


def test_mark_notification_read_rejects_an_unknown_notification_id(tmp_path) -> None:
    repository = SQLiteRepository(tmp_path / "notifications.sqlite3")

    with pytest.raises(KeyError, match="unknown notification"):
        repository.mark_notification_read("missing")
