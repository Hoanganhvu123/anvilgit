"""AnvilGit component node `webhooks.hmac_sign`."""

from __future__ import annotations

from ..base import WebhooksComponentBase


class WebhooksHmacSignNode(WebhooksComponentBase):
    """Implements the `hmac_sign` workflow node in category `webhooks`."""

    node_id: str = "webhooks.hmac_sign"
    display_name: str = "HmacSign"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
