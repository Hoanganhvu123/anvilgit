"""Workflow trigger node for inbound SAML 2.0 webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_saml_event


class SamlWebhookNode:
    """Validates and normalizes SAML 2.0 webhook deliveries."""

    node_id = "bundle.saml.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_saml_event(event_type, payload)
