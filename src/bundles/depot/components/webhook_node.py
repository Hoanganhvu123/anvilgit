"""Workflow trigger node for inbound Depot webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_depot_event


class DepotWebhookNode:
    """Validates and normalizes Depot webhook deliveries."""

    node_id = "bundle.depot.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_depot_event(event_type, payload)
