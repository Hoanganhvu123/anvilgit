"""Workflow trigger node for inbound Cosign webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_cosign_event


class CosignWebhookNode:
    """Validates and normalizes Cosign webhook deliveries."""

    node_id = "bundle.cosign.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_cosign_event(event_type, payload)
