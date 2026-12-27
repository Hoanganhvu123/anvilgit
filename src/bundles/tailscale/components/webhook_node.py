"""Workflow trigger node for inbound Tailscale webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_tailscale_event


class TailscaleWebhookNode:
    """Validates and normalizes Tailscale webhook deliveries."""

    node_id = "bundle.tailscale.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_tailscale_event(event_type, payload)
