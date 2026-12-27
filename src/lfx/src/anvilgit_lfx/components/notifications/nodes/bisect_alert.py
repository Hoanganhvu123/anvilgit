"""AnvilGit component node `notifications.bisect_alert`."""

from __future__ import annotations

from ..base import NotificationsComponentBase


class NotificationsBisectAlertNode(NotificationsComponentBase):
    """Implements the `bisect_alert` workflow node in category `notifications`."""

    node_id: str = "notifications.bisect_alert"
    display_name: str = "BisectAlert"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
