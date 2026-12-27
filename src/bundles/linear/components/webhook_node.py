"""Workflow trigger node for inbound Linear webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_linear_event


class LinearWebhookNode:
    """Validates and normalizes Linear webhook deliveries."""

    node_id = "bundle.linear.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_linear_event(event_type, payload)
