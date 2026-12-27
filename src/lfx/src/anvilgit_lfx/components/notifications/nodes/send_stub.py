"""AnvilGit component node `notifications.send_stub`."""

from __future__ import annotations

from ..base import NotificationsComponentBase


class NotificationsSendStubNode(NotificationsComponentBase):
    """Implements the `send_stub` workflow node in category `notifications`."""

    node_id: str = "notifications.send_stub"
    display_name: str = "SendStub"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
