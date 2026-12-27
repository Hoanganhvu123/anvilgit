"""Workflow trigger node for inbound Radicle webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_radicle_event


class RadicleWebhookNode:
    """Validates and normalizes Radicle webhook deliveries."""

    node_id = "bundle.radicle.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_radicle_event(event_type, payload)
