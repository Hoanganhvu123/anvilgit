"""AnvilGit component node `webhooks.header_build`."""

from __future__ import annotations

from ..base import WebhooksComponentBase


class WebhooksHeaderBuildNode(WebhooksComponentBase):
    """Implements the `header_build` workflow node in category `webhooks`."""

    node_id: str = "webhooks.header_build"
    display_name: str = "HeaderBuild"

    def run(self, payload: dict[str, object] | None = None) -> dict[str, object]:
        data = dict(payload or {})
        return {
            "node_id": self.node_id,
            "category": self.category,
            "status": "ok",
            "field_count": len(data),
        }
