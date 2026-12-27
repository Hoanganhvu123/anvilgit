"""AnvilGit component node `webhooks.ssrf_screen`."""

from __future__ import annotations

from ..base import WebhooksComponentBase


class WebhooksSsrfScreenNode(WebhooksComponentBase):
    """Implements the `ssrf_screen` workflow node in category `webhooks`."""

    node_id: str = "webhooks.ssrf_screen"
    display_name: str = "SsrfScreen"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
