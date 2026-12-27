"""Workflow trigger node for inbound Antigravity webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_antigravity_event


class AntigravityWebhookNode:
    """Validates and normalizes Antigravity webhook deliveries."""

    node_id = "bundle.antigravity.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_antigravity_event(event_type, payload)
