"""AnvilGit component node `webhooks.hmac_verify`."""

from __future__ import annotations

from ..base import WebhooksComponentBase


class WebhooksHmacVerifyNode(WebhooksComponentBase):
    """Implements the `hmac_verify` workflow node in category `webhooks`."""

    node_id: str = "webhooks.hmac_verify"
    display_name: str = "HmacVerify"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
