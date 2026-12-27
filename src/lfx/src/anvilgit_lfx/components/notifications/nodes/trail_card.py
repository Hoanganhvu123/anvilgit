"""AnvilGit component node `notifications.trail_card`."""

from __future__ import annotations

from ..base import NotificationsComponentBase


class NotificationsTrailCardNode(NotificationsComponentBase):
    """Implements the `trail_card` workflow node in category `notifications`."""

    node_id: str = "notifications.trail_card"
    display_name: str = "TrailCard"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
