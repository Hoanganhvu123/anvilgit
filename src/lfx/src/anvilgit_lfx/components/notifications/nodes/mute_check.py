"""AnvilGit component node `notifications.mute_check`."""

from __future__ import annotations

from ..base import NotificationsComponentBase


class NotificationsMuteCheckNode(NotificationsComponentBase):
    """Implements the `mute_check` workflow node in category `notifications`."""

    node_id: str = "notifications.mute_check"
    display_name: str = "MuteCheck"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
