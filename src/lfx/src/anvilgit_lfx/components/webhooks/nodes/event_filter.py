"""AnvilGit component node `webhooks.event_filter`."""

from __future__ import annotations

from ..base import WebhooksComponentBase


class WebhooksEventFilterNode(WebhooksComponentBase):
    """Implements the `event_filter` workflow node in category `webhooks`."""

    node_id: str = "webhooks.event_filter"
    display_name: str = "EventFilter"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
