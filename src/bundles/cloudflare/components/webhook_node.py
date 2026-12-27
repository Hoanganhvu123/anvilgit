"""Workflow trigger node for inbound Cloudflare webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_cloudflare_event


class CloudflareWebhookNode:
    """Validates and normalizes Cloudflare webhook deliveries."""

    node_id = "bundle.cloudflare.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_cloudflare_event(event_type, payload)
