"""AnvilGit component node `webhooks.retry_delay`."""

from __future__ import annotations

from ..base import WebhooksComponentBase


class WebhooksRetryDelayNode(WebhooksComponentBase):
    """Implements the `retry_delay` workflow node in category `webhooks`."""

    node_id: str = "webhooks.retry_delay"
    display_name: str = "RetryDelay"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
