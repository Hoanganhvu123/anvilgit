"""AnvilGit component node `webhooks.dlq_route`."""

from __future__ import annotations

from ..base import WebhooksComponentBase


class WebhooksDlqRouteNode(WebhooksComponentBase):
    """Implements the `dlq_route` workflow node in category `webhooks`."""

    node_id: str = "webhooks.dlq_route"
    display_name: str = "DlqRoute"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
