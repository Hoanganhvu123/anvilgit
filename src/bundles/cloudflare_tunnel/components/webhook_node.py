"""Workflow trigger node for inbound Cloudflare Tunnel webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_cloudflare_tunnel_event


class CloudflareTunnelWebhookNode:
    """Validates and normalizes Cloudflare Tunnel webhook deliveries."""

    node_id = "bundle.cloudflare_tunnel.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_cloudflare_tunnel_event(event_type, payload)
