"""Workflow trigger node for inbound Woodpecker CI webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_woodpecker_event


class WoodpeckerWebhookNode:
    """Validates and normalizes Woodpecker CI webhook deliveries."""

    node_id = "bundle.woodpecker.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_woodpecker_event(event_type, payload)
