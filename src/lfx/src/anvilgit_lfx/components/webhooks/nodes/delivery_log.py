"""AnvilGit component node `webhooks.delivery_log`."""

from __future__ import annotations

from ..base import WebhooksComponentBase


class WebhooksDeliveryLogNode(WebhooksComponentBase):
    """Implements the `delivery_log` workflow node in category `webhooks`."""

    node_id: str = "webhooks.delivery_log"
    display_name: str = "DeliveryLog"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
