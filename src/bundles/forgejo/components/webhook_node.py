"""Workflow trigger node for inbound Forgejo webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_forgejo_event


class ForgejoWebhookNode:
    """Validates and normalizes Forgejo webhook deliveries."""

    node_id = "bundle.forgejo.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_forgejo_event(event_type, payload)
