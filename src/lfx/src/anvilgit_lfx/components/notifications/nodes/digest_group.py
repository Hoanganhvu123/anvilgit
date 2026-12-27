"""AnvilGit component node `notifications.digest_group`."""

from __future__ import annotations

from ..base import NotificationsComponentBase


class NotificationsDigestGroupNode(NotificationsComponentBase):
    """Implements the `digest_group` workflow node in category `notifications`."""

    node_id: str = "notifications.digest_group"
    display_name: str = "DigestGroup"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
