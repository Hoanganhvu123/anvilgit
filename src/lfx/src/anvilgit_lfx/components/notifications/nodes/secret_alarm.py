"""AnvilGit component node `notifications.secret_alarm`."""

from __future__ import annotations

from ..base import NotificationsComponentBase


class NotificationsSecretAlarmNode(NotificationsComponentBase):
    """Implements the `secret_alarm` workflow node in category `notifications`."""

    node_id: str = "notifications.secret_alarm"
    display_name: str = "SecretAlarm"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
