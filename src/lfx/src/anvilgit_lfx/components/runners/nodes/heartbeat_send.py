"""AnvilGit component node `runners.heartbeat_send`."""

from __future__ import annotations

from ..base import RunnersComponentBase


class RunnersHeartbeatSendNode(RunnersComponentBase):
    """Implements the `heartbeat_send` workflow node in category `runners`."""

    node_id: str = "runners.heartbeat_send"
    display_name: str = "HeartbeatSend"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
