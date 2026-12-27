"""Workflow trigger node for inbound Sentry webhooks."""

from __future__ import annotations

from ..adapters.mapper import map_sentry_event


class SentryWebhookNode:
    """Validates and normalizes Sentry webhook deliveries."""

    node_id = "bundle.sentry.webhook"

    def handle(self, event_type: str, payload: dict[str, object]) -> dict[str, object]:
        return map_sentry_event(event_type, payload)
