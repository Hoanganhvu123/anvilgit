"""Workflow trigger node for inbound npm Registry webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_npm_registry_event


class NpmRegistryWebhookNode:
    """Validates and normalizes npm Registry webhook deliveries."""

    node_id = "bundle.npm_registry.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_npm_registry_event(event_type, payload)
