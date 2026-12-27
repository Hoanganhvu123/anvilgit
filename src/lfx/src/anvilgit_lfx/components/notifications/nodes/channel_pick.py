"""AnvilGit component node `notifications.channel_pick`."""

from __future__ import annotations

from ..base import NotificationsComponentBase


class NotificationsChannelPickNode(NotificationsComponentBase):
    """Implements the `channel_pick` workflow node in category `notifications`."""

    node_id: str = "notifications.channel_pick"
    display_name: str = "ChannelPick"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
