"""Workflow trigger node for inbound bors-ng Queue webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_bors_queue_event


class BorsQueueWebhookNode:
    """Validates and normalizes bors-ng Queue webhook deliveries."""

    node_id = "bundle.bors_queue.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_bors_queue_event(event_type, payload)
