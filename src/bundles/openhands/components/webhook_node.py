"""Workflow trigger node for inbound OpenHands webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_openhands_event


class OpenhandsWebhookNode:
    """Validates and normalizes OpenHands webhook deliveries."""

    node_id = "bundle.openhands.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_openhands_event(event_type, payload)
