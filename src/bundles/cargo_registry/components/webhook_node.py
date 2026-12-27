"""Workflow trigger node for inbound Cargo Registry webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_cargo_registry_event


class CargoRegistryWebhookNode:
    """Validates and normalizes Cargo Registry webhook deliveries."""

    node_id = "bundle.cargo_registry.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_cargo_registry_event(event_type, payload)
