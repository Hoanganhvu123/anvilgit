"""Workflow trigger node for inbound Snyk webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_snyk_event


class SnykWebhookNode:
    """Validates and normalizes Snyk webhook deliveries."""

    node_id = "bundle.snyk.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_snyk_event(event_type, payload)
