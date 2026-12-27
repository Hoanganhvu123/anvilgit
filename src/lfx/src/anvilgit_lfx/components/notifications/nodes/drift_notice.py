"""AnvilGit component node `notifications.drift_notice`."""

from __future__ import annotations

from ..base import NotificationsComponentBase


class NotificationsDriftNoticeNode(NotificationsComponentBase):
    """Implements the `drift_notice` workflow node in category `notifications`."""

    node_id: str = "notifications.drift_notice"
    display_name: str = "DriftNotice"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
