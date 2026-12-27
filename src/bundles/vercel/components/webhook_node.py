"""Workflow trigger node for inbound Vercel webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_vercel_event


class VercelWebhookNode:
    """Validates and normalizes Vercel webhook deliveries."""

    node_id = "bundle.vercel.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_vercel_event(event_type, payload)
