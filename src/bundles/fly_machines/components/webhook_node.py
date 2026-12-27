"""Workflow trigger node for inbound Fly Machines webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_fly_machines_event


class FlyMachinesWebhookNode:
    """Validates and normalizes Fly Machines webhook deliveries."""

    node_id = "bundle.fly_machines.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_fly_machines_event(event_type, payload)
