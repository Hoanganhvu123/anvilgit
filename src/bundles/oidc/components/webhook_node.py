"""Workflow trigger node for inbound OIDC Provider webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_oidc_event


class OidcWebhookNode:
    """Validates and normalizes OIDC Provider webhook deliveries."""

    node_id = "bundle.oidc.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_oidc_event(event_type, payload)
